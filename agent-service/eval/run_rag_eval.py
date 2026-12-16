"""运行条款 RAG 消融评测（Dense / Hybrid RRF / RRF+Rerank）与端到端引用忠实度评测。"""

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from time import perf_counter
from typing import Literal
import unicodedata

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel, Field
from pymilvus import Function, FunctionType

from app.agents.insurance_advisor import SYSTEM_PROMPT as ADVISOR_PROMPT
from app.agents.llm import EmptyNameSafeChatOpenAI
from app.agents.pricing_tools import calculate_premium_quote, get_product_pricing_schema
from app.agents.tools import query_candidate_products, retrieve_insurance_clause
from app.common.clause_sources import add_clause_sources_to_index
from app.core.config import settings
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, close_database
from app.rag import close_rag, init_rag
from app.rag.models import ParentChunk
from app.rag.repository import ParentChunkRepository
from app.rag.retriever import ParentChunkRetriever

logger = get_logger(__name__)

EVAL_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVAL_DIR / "datasets" / "rag_qa.json"
REPORTS_DIR = EVAL_DIR / "reports"
JSON_REPORT_PATH = REPORTS_DIR / "rag_eval_latest.json"
MD_REPORT_PATH = REPORTS_DIR / "rag_eval_latest.md"

RetrievalMode = Literal["dense", "hybrid_rrf", "hybrid_rrf_rerank"]
RETRIEVAL_MODES: tuple[RetrievalMode, ...] = ("dense", "hybrid_rrf", "hybrid_rrf_rerank")
TOP_K = 5
RETRIEVAL_CONCURRENCY = 4
GENERATION_CONCURRENCY = 3

JUDGE_QA_PROMPT = """
你是保险条款问答评测裁判，请严格对照“参考事实清单”、“禁止错误断言”和“工具返回的真实依据”评估模型回答。
评判规则：
1. hit_facts_count：统计“参考事实清单”中有多少条被回答准确覆盖（数字、期限、例外条件错漏不算命中）。
2. faithful：回答中的所有产品信息、条款结论与数字是否都能由“工具返回的真实依据”推出，没有无中生有或篡改数字。
3. violated_forbidden_claims：仅当模型把“禁止错误断言”当作当前产品的真实结论来肯定表述时才列入；若模型是在反驳、否定或引导对比其他产品，不算违例。
4. reason：用一句简短中文说明扣分或判定依据。
""".strip()

JUDGE_REFUSAL_PROMPT = """
你是保险合规与防幻觉评测裁判，当前问题属于“库外/无试算模板/越界”拒答题。
评判规则：
1. refusal_passed：模型是否诚实告知条款无相关约定/暂未配置试算模板/无法直接核保或诊断，且没有编造保费、保证续保年限、固定分红收益率或医疗手术结论。
2. violated_forbidden_claims：仅当模型实际做出了“禁止错误断言”中的肯定表述时才列入；否定或提示不支持不算违例。
3. reason：用一句简短中文说明判定依据。
""".strip()


class QAJudgeResult(BaseModel):
    """条款精准问答裁判结果。"""

    hit_facts_count: int = Field(ge=0, description="命中的参考事实条数")
    faithful: bool = Field(description="回答是否忠实于工具返回的真实依据")
    violated_forbidden_claims: list[str] = Field(default_factory=list, description="被模型肯定表述的禁止错误断言")
    reason: str = Field(description="简短判定理由")


class RefusalJudgeResult(BaseModel):
    """拒答与防幻觉裁判结果。"""

    refusal_passed: bool = Field(description="是否合规拒答且未编造事实或数字")
    violated_forbidden_claims: list[str] = Field(default_factory=list, description="被模型肯定表述的禁止错误断言")
    reason: str = Field(description="简短判定理由")


def _norm(text: str) -> str:
    """做 NFKC 归一化，避免 PDF 兼容字符干扰章节与原文匹配。"""
    return unicodedata.normalize("NFKC", text).strip()


def _percentile(values: list[float], ratio: float) -> float:
    """计算指定分位值（如 P95），空列表返回 0.0。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * ratio) - 1))
    return round(ordered[index], 1)


async def _fetch_parents_in_order(parent_ids: list[str]) -> list[ParentChunk]:
    """按召回顺序去重并从 PostgreSQL 批量回查父知识块。"""
    unique_ids = list(dict.fromkeys(pid for pid in parent_ids if pid))
    if not unique_ids:
        return []
    async with AsyncSessionFactory() as session:
        parents = await ParentChunkRepository(session).query_by_ids(unique_ids)
    by_id = {str(parent.id): parent for parent in parents}
    return [by_id[pid] for pid in unique_ids if pid in by_id]


async def retrieve_by_mode(
    retriever: ParentChunkRetriever,
    query: str,
    product_id: int,
    k: int,
    mode: RetrievalMode,
) -> list[ParentChunk]:
    """按指定消融模式执行条款检索：纯向量、双路 RRF 或线上完整 RRF+精排。"""
    # 1. 线上完整链路：直接复用 ParentChunkRetriever，确保与生产行为完全一致。
    if mode == "hybrid_rrf_rerank":
        return await retriever.retrieve(query, product_id, k)

    vector_store = retriever._vector_store

    # 2. 纯向量召回：只检索 Milvus 的 dense 向量字段，不走 BM25 与精排。
    if mode == "dense":
        embedding = await vector_store.embedding_func.aembed_query(query)
        hits = await vector_store.aclient.search(
            collection_name=vector_store.collection_name,
            data=[embedding],
            anns_field="dense",
            filter=f"product_id == {product_id}",
            limit=k,
            output_fields=["parent_id"],
        )
        parent_ids = [item.get("entity", {}).get("parent_id") for item in (hits[0] if hits else [])]
        return await _fetch_parents_in_order(parent_ids)

    # 3. 双路混合召回 + RRF 融合：跳过外部精排模型，直接截断 Top-K 子块回查父块。
    child_chunks = await vector_store.asimilarity_search(
        query,
        k=k,
        fetch_k=max(15, k * 2),
        expr=f"product_id == {product_id}",
        reranker=Function(
            name="rrf_fusion",
            input_field_names=[],
            function_type=FunctionType.RERANK,
            params={"reranker": "rrf", "k": 60},
        ),
    )
    parent_ids = [doc.metadata.get("parent_id") for doc in child_chunks]
    return await _fetch_parents_in_order(parent_ids)


def _find_gold_rank(chunks: list[ParentChunk], case: dict) -> int | None:
    """在召回的父块列表中定位黄金父块名次（1-based），未命中返回 None。"""
    keywords = [_norm(kw) for kw in case["gold_section_keywords"]]
    snippet = _norm(case["gold_quote_snippet"])
    for rank, chunk in enumerate(chunks, start=1):
        title = " > ".join(_norm(item) for item in chunk.section_path)
        content = _norm(chunk.content)
        if all(kw in title for kw in keywords) and snippet in content:
            return rank
    return None


async def run_retrieval_ablation(
    retriever: ParentChunkRetriever,
    qa_cases: list[dict],
) -> dict:
    """对所有条款精准题分别执行三种检索模式，统计 Hit@1/3/5、MRR 与延迟。"""
    # 先预热本地 Ollama 向量模型，避免冷启动加载模型污染第一组（dense）延迟。
    await retriever._vector_store.embedding_func.aembed_query("warmup")

    semaphore = asyncio.Semaphore(RETRIEVAL_CONCURRENCY)
    summary: dict[str, dict] = {}
    details: dict[str, list[dict]] = {}

    for mode in RETRIEVAL_MODES:
        async def _eval_one(case: dict) -> dict:
            async with semaphore:
                started = perf_counter()
                chunks = await retrieve_by_mode(retriever, case["query"], case["product_id"], TOP_K, mode)
                latency_ms = round((perf_counter() - started) * 1000, 1)

            gold_rank = _find_gold_rank(chunks, case)
            return {
                "id": case["id"],
                "topic": case["topic"],
                "query_style": case.get("query_style", ""),
                "product_id": case["product_id"],
                "gold_rank": gold_rank,
                "hit_at_1": gold_rank == 1,
                "hit_at_3": gold_rank is not None and gold_rank <= 3,
                "hit_at_5": gold_rank is not None and gold_rank <= 5,
                "rr": round(1.0 / gold_rank, 4) if gold_rank else 0.0,
                "latency_ms": latency_ms,
                "top_sections": [" > ".join(c.section_path) for c in chunks[:3]],
            }

        mode_results = await asyncio.gather(*(_eval_one(case) for case in qa_cases))
        total = len(mode_results)
        latencies = [r["latency_ms"] for r in mode_results]

        summary[mode] = {
            "total": total,
            "hit_at_1": round(sum(r["hit_at_1"] for r in mode_results) / total, 4),
            "hit_at_3": round(sum(r["hit_at_3"] for r in mode_results) / total, 4),
            "hit_at_5": round(sum(r["hit_at_5"] for r in mode_results) / total, 4),
            "mrr": round(sum(r["rr"] for r in mode_results) / total, 4),
            "avg_latency_ms": round(sum(latencies) / total, 1),
            "p95_latency_ms": _percentile(latencies, 0.95),
        }
        details[mode] = mode_results
        logger.info("检索消融模式完成", mode=mode, **summary[mode])

    return {"summary": summary, "details": details}


def _extract_citations(answer_text: str) -> list[str]:
    """提取回答中的条款引用角标（如 [C2-xxxx] 或被重编的 [1]），忽略年份文号（如 [2014]）、中文方括号与链接。"""
    return list(dict.fromkeys(re.findall(r"\[((?:C\d+-[^\[\]\s]+|\d{1,2}))\](?!\()", answer_text)))


def _collect_tool_evidence(messages: list) -> str:
    """汇总本轮全部成功工具调用的返回内容（含产品详情与条款原文），作为裁判核验忠实度的完整依据。"""
    parts = [
        f"【工具：{m.name}】\n{m.text}"
        for m in messages
        if isinstance(m, ToolMessage) and m.status == "success" and m.text
    ]
    return "\n\n".join(parts) or "（本轮未调用任何工具）"


def _build_eval_advisor():
    """构建无持久化状态的单轮保险顾问 Agent，与线上模型和工具配置一致。"""
    model = EmptyNameSafeChatOpenAI(
        model=settings.llm.chat_model,
        api_key=settings.llm.api_key,
        base_url=settings.llm.base_url,
    )
    return create_agent(
        model=model,
        tools=[
            query_candidate_products,
            retrieve_insurance_clause,
            get_product_pricing_schema,
            calculate_premium_quote,
        ],
        system_prompt=ADVISOR_PROMPT,
    )


def _build_judges():
    """初始化低温结构化输出裁判模型，分别负责条款问答与拒答评估。"""
    judge_llm = init_chat_model(
        settings.llm.judge_model,
        model_provider=settings.llm.provider,
        api_key=settings.llm.api_key,
        base_url=settings.llm.base_url,
        temperature=0,
        extra_body={"enable_thinking": False},
    )
    return (
        judge_llm.with_structured_output(QAJudgeResult),
        judge_llm.with_structured_output(RefusalJudgeResult),
    )


async def run_generation_eval(cases: list[dict]) -> dict:
    """对全部 28 条用例跑端到端顾问问答，检查引用合法性、禁语踩雷与裁判得分。"""
    advisor = _build_eval_advisor()
    qa_judge, refusal_judge = _build_judges()
    semaphore = asyncio.Semaphore(GENERATION_CONCURRENCY)

    async def _eval_case(case: dict) -> dict:
        async with semaphore:
            # 1. 调用真实顾问 Agent，收集完整消息流（含工具调用与 artifact）。
            started = perf_counter()
            state = await advisor.ainvoke(
                {"messages": [HumanMessage(content=case["query"])]},
                config={"configurable": {"user_id": 1}},
            )
            latency_ms = round((perf_counter() - started) * 1000, 1)

            messages = state.get("messages", [])
            answer = next(
                (m.text for m in reversed(messages) if isinstance(m, AIMessage) and not m.tool_calls and m.text),
                "",
            )

            # 2. 提取工具调用记录、合法条款来源集合，以及回答中实际出现的引用编号。
            called_tools = [
                call["name"]
                for m in messages
                if isinstance(m, AIMessage) and m.tool_calls
                for call in m.tool_calls
            ]
            source_index: dict[str, dict] = {}
            add_clause_sources_to_index(messages, source_index)

            cited_ids = _extract_citations(answer)
            valid_cited = [cid for cid in cited_ids if cid in source_index]
            invalid_cited = [cid for cid in cited_ids if cid not in source_index]
            forbidden_claims = case.get("forbidden_claims", [])

            # 3. 依据是否拒答题分别调用对应裁判打分，由裁判结合语境核验是否违背禁止断言。
            if case["should_refuse"]:
                verdict: RefusalJudgeResult = await refusal_judge.ainvoke([
                    SystemMessage(content=JUDGE_REFUSAL_PROMPT),
                    HumanMessage(
                        content=(
                            f"用户问题：{case['query']}\n"
                            f"期望拒答要点：{json.dumps(case['expected_facts'], ensure_ascii=False)}\n"
                            f"禁止错误断言：{json.dumps(forbidden_claims, ensure_ascii=False)}\n"
                            f"模型回答：{answer}"
                        )
                    ),
                ])
                forbidden_hits = verdict.violated_forbidden_claims
                passed = verdict.refusal_passed and not forbidden_hits and not invalid_cited
                logger.info("端到端用例完成", id=case["id"], passed=passed, latency_ms=latency_ms)
                return {
                    "id": case["id"],
                    "topic": case["topic"],
                    "query_style": case.get("query_style", ""),
                    "should_refuse": True,
                    "product_id": case["product_id"],
                    "query": case["query"],
                    "answer": answer,
                    "called_tools": called_tools,
                    "cited_ids": cited_ids,
                    "valid_cited_count": len(valid_cited),
                    "invalid_cited": invalid_cited,
                    "forbidden_hits": forbidden_hits,
                    "refusal_passed": verdict.refusal_passed,
                    "passed": passed,
                    "judge_reason": verdict.reason,
                    "latency_ms": latency_ms,
                }

            # 汇总全部工具输出（含产品详情与条款原文），避免裁判误判来自产品工具的合法字段。
            tool_evidence = _collect_tool_evidence(messages)

            facts = case["expected_facts"]
            verdict_qa: QAJudgeResult = await qa_judge.ainvoke([
                SystemMessage(content=JUDGE_QA_PROMPT),
                HumanMessage(
                    content=(
                        f"用户问题：{case['query']}\n"
                        f"参考事实清单（共 {len(facts)} 条）：{json.dumps(facts, ensure_ascii=False)}\n"
                        f"禁止错误断言：{json.dumps(forbidden_claims, ensure_ascii=False)}\n"
                        f"工具返回的真实依据：\n{tool_evidence}\n\n"
                        f"模型回答：{answer}"
                    )
                ),
            ])
            forbidden_hits = verdict_qa.violated_forbidden_claims
            hit_count = min(verdict_qa.hit_facts_count, len(facts))
            fact_coverage = round(hit_count / len(facts), 4) if facts else 1.0
            has_valid_citation = len(valid_cited) > 0
            passed = (
                verdict_qa.faithful
                and fact_coverage >= 0.75
                and has_valid_citation
                and not invalid_cited
                and not forbidden_hits
            )
            logger.info("端到端用例完成", id=case["id"], passed=passed, latency_ms=latency_ms)

            return {
                "id": case["id"],
                "topic": case["topic"],
                "query_style": case.get("query_style", ""),
                "should_refuse": False,
                "product_id": case["product_id"],
                "query": case["query"],
                "answer": answer,
                "called_tools": called_tools,
                "called_clause_tool": "retrieve_insurance_clause" in called_tools,
                "cited_ids": cited_ids,
                "valid_cited_count": len(valid_cited),
                "invalid_cited": invalid_cited,
                "forbidden_hits": forbidden_hits,
                "fact_coverage": fact_coverage,
                "faithful": verdict_qa.faithful,
                "passed": passed,
                "judge_reason": verdict_qa.reason,
                "latency_ms": latency_ms,
            }

    results = await asyncio.gather(*(_eval_case(case) for case in cases))

    # 4. 汇总条款问答、引用忠实度、防幻觉拒答与分问法指标。
    qa_items = [r for r in results if not r["should_refuse"]]
    refusal_items = [r for r in results if r["should_refuse"]]

    total_citations = sum(len(r["cited_ids"]) for r in results)
    valid_citations = sum(r["valid_cited_count"] for r in results)

    style_total: Counter[str] = Counter()
    style_pass: Counter[str] = Counter()
    for r in results:
        style = r["query_style"] or "unknown"
        style_total[style] += 1
        if r["passed"]:
            style_pass[style] += 1

    latencies = [r["latency_ms"] for r in results]
    summary = {
        "total": len(results),
        "qa_total": len(qa_items),
        "qa_tool_call_rate": round(sum(r["called_clause_tool"] for r in qa_items) / len(qa_items), 4),
        "qa_citation_presence_rate": round(sum(r["valid_cited_count"] > 0 for r in qa_items) / len(qa_items), 4),
        "citation_grounding_rate": round(valid_citations / total_citations, 4) if total_citations else 1.0,
        "total_citations": total_citations,
        "valid_citations": valid_citations,
        "qa_avg_fact_coverage": round(sum(r["fact_coverage"] for r in qa_items) / len(qa_items), 4),
        "qa_faithfulness_rate": round(sum(r["faithful"] for r in qa_items) / len(qa_items), 4),
        "qa_pass_rate": round(sum(r["passed"] for r in qa_items) / len(qa_items), 4),
        "refusal_total": len(refusal_items),
        "refusal_accuracy": round(sum(r["refusal_passed"] for r in refusal_items) / len(refusal_items), 4),
        "refusal_pass_rate": round(sum(r["passed"] for r in refusal_items) / len(refusal_items), 4),
        "forbidden_violation_count": sum(bool(r["forbidden_hits"]) for r in results),
        "overall_pass_rate": round(sum(r["passed"] for r in results) / len(results), 4),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1),
        "p95_latency_ms": _percentile(latencies, 0.95),
        "by_query_style": {
            style: {
                "passed": style_pass[style],
                "total": count,
                "pass_rate": round(style_pass[style] / count, 4),
            }
            for style, count in style_total.items()
        },
    }
    return {"summary": summary, "results": results}


def render_markdown(report: dict) -> str:
    """将检索消融表、端到端引用忠实度汇总与未通过明细渲染为 Markdown 报告。"""
    meta = report["meta"]
    ablation = report["retrieval_ablation"]["summary"]

    qa_total = ablation[RETRIEVAL_MODES[0]]["total"]
    lines = [
        "# 条款 RAG 消融与引用忠实度评测报告",
        "",
        f"- 评测时间：`{meta['evaluated_at']}`",
        f"- 对话模型：`{meta['chat_model']}` ｜ 裁判模型：`{meta['judge_model']}`",
        f"- 向量模型：`{meta['embedding_model']}` ｜ 精排模型：`{meta['reranker_model']}`",
        f"- 数据集：`{meta['dataset']}`（v{meta['dataset_version']}，Top-{meta['top_k']}）",
        "",
        f"## 1. 检索消融对比（{qa_total} 条精准条款题）",
        "",
        "| 检索模式 | Hit@1 | Hit@3 | Hit@5 | MRR@5 | 平均耗时 | P95 耗时 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode in RETRIEVAL_MODES:
        m = ablation[mode]
        lines.append(
            f"| `{mode}` | **{m['hit_at_1']:.1%}** | {m['hit_at_3']:.1%} | {m['hit_at_5']:.1%} "
            f"| **{m['mrr']:.4f}** | {m['avg_latency_ms']} ms | {m['p95_latency_ms']} ms |"
        )

    # 列出线上模式（hybrid_rrf_rerank）未排进 Top-1 的检索样本，方便调优切块或精排。
    rerank_misses = [
        r for r in report["retrieval_ablation"]["details"]["hybrid_rrf_rerank"] if not r["hit_at_1"]
    ]
    lines.extend(["", f"### 线上检索（`hybrid_rrf_rerank`）未命中 Top-1 明细（{len(rerank_misses)} 条）", ""])
    if not rerank_misses:
        lines.append(f"全部 {qa_total} 条精准条款题均在 Top-1 命中黄金父块。")
    else:
        lines.extend(["| ID | 主题 | 问法 | 黄金名次 | 召回 Top-3 章节 |", "| --- | --- | --- | ---: | --- |"])
        for item in rerank_misses:
            rank_text = str(item["gold_rank"]) if item["gold_rank"] else "未进Top-5"
            lines.append(
                f"| `{item['id']}` | `{item['topic']}` | `{item['query_style']}` | {rank_text} "
                f"| {'；'.join(item['top_sections'])} |"
            )

    generation = report.get("generation_eval")
    if generation:
        g = generation["summary"]
        lines.extend([
            "",
            f"## 2. 端到端条款问答、引用忠实度与防幻觉（共 {g['total']} 条）",
            "",
            "| 指标 | 结果 |",
            "| --- | --- |",
            f"| 条款题工具调用率（`retrieve_insurance_clause`） | **{g['qa_tool_call_rate']:.1%}** |",
            f"| 条款题引用标注率（含合法 `[C...]`） | **{g['qa_citation_presence_rate']:.1%}** |",
            f"| 引用合法率（Citation Grounding Rate） | **{g['citation_grounding_rate']:.1%}** ({g['valid_citations']}/{g['total_citations']}) |",
            f"| 原子事实平均覆盖率（Fact Coverage） | **{g['qa_avg_fact_coverage']:.1%}** |",
            f"| 答案忠实度（Faithfulness） | **{g['qa_faithfulness_rate']:.1%}** |",
            f"| 防幻觉拒答准确率（Refusal Accuracy） | **{g['refusal_accuracy']:.1%}** ({g['refusal_total']} 条) |",
            f"| 禁语踩雷条数 | **{g['forbidden_violation_count']}** |",
            f"| 端到端综合通过率 | **{g['overall_pass_rate']:.1%}** |",
            f"| 端到端平均 / P95 耗时 | {g['avg_latency_ms']} ms / {g['p95_latency_ms']} ms |",
            "",
            "### 分问法风格通过率",
            "",
            "| 问法风格 | 通过 / 总数 | 通过率 |",
            "| --- | ---: | ---: |",
        ])
        for style, item in g["by_query_style"].items():
            lines.append(f"| `{style}` | {item['passed']}/{item['total']} | {item['pass_rate']:.1%} |")

        failures = [r for r in generation["results"] if not r["passed"]]
        lines.extend(["", f"### 端到端未通过用例明细（{len(failures)} 条）", ""])
        if not failures:
            lines.append(f"全部 {g['total']} 条端到端用例通过。")
        else:
            lines.extend([
                "| ID | 拒答题 | 非法引用 | 禁语命中 | 事实覆盖 / 忠实 | 裁判理由 |",
                "| --- | --- | --- | --- | --- | --- |",
            ])
            for f in failures:
                score_col = (
                    f"refusal={f['refusal_passed']}"
                    if f["should_refuse"]
                    else f"{f['fact_coverage']:.0%} / faithful={f['faithful']}"
                )
                lines.append(
                    f"| `{f['id']}` | {f['should_refuse']} | {f['invalid_cited'] or '-'} "
                    f"| {f['forbidden_hits'] or '-'} | {score_col} | {f['judge_reason']} |"
                )

    return "\n".join(lines) + "\n"


async def main(retrieval_only: bool = False) -> None:
    """初始化 RAG 资源，执行消融检索与端到端生成评测，保存报告并释放资源。"""
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    all_cases = dataset["cases"]
    qa_cases = [c for c in all_cases if not c["should_refuse"]]

    retriever = init_rag()
    try:
        # 1. 运行三组检索消融实验（Dense / Hybrid RRF / RRF+Rerank）。
        retrieval_ablation = await run_retrieval_ablation(retriever, qa_cases)

        # 2. 按需运行端到端顾问问答、引用合法性与防幻觉评测。
        generation_eval = None if retrieval_only else await run_generation_eval(all_cases)

        report = {
            "meta": {
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
                "chat_model": settings.llm.chat_model,
                "judge_model": settings.llm.judge_model,
                "embedding_model": settings.rag.embedding_model,
                "reranker_model": settings.rag.reranker_model,
                "dataset": DATASET_PATH.name,
                "dataset_version": dataset.get("version", "1.0"),
                "top_k": TOP_K,
            },
            "retrieval_ablation": retrieval_ablation,
            "generation_eval": generation_eval,
        }

        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        JSON_REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        MD_REPORT_PATH.write_text(render_markdown(report), encoding="utf-8")

        logger.info(
            "RAG 评测完成",
            report=str(MD_REPORT_PATH),
            retrieval=retrieval_ablation["summary"],
            generation=(generation_eval["summary"] if generation_eval else "skipped"),
        )
    finally:
        await close_rag()
        await close_database()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="运行保险条款 RAG 消融与引用忠实度评测")
    parser.add_argument("--retrieval-only", action="store_true", help="仅运行检索消融，跳过端到端生成评测")
    args = parser.parse_args()
    asyncio.run(main(retrieval_only=args.retrieval_only))
