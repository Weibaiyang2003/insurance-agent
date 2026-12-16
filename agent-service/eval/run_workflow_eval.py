"""运行端到端多轮工作流与工具编排评测（方案 HITL、保费试算、理赔与跨子图切换）。"""

import argparse
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
import math
from pathlib import Path
import re
from time import perf_counter
from uuid import uuid4

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from sqlalchemy import delete

from app.agents.orchestrator import init_insurance_agent
from app.common.clause_sources import add_clause_sources_to_index
from app.common.interrupts import extract_pending_interrupt, iter_state_message_lists
from app.core.config import settings
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, close_database
from app.modules.auth.models import User
from app.modules.claim.models import Claim
from app.modules.insurance_plan.models import InsurancePlan, InsurancePlanItem
from app.modules.insurance_plan.repository import InsurancePlanRepository
from app.modules.policy.models import Policy
from app.modules.premium.models import PremiumQuote
from app.rag import close_rag, init_rag

logger = get_logger(__name__)

EVAL_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVAL_DIR / "datasets" / "workflow_e2e.json"
REPORTS_DIR = EVAL_DIR / "reports"
JSON_REPORT_PATH = REPORTS_DIR / "workflow_eval_latest.json"
MD_REPORT_PATH = REPORTS_DIR / "workflow_eval_latest.md"

CASE_CONCURRENCY = 2


def _percentile(values: list[float], ratio: float) -> float:
    """计算指定分位值（如 P95），空列表返回 0.0。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * ratio) - 1))
    return round(ordered[index], 1)


def _extract_citations(answer_text: str) -> list[str]:
    """提取回答中的条款引用角标（如 [C2-xxxx] 或被重编的 [1]），忽略年份文号、普通中文方括号和链接。"""
    return list(dict.fromkeys(re.findall(r"\[((?:C\d+-[^\[\]\s]+|\d{1,2}))\](?!\()", answer_text)))


def _collect_unique_messages(snapshot) -> list[BaseMessage]:
    """遍历主图和子图状态快照，按消息 ID 去重收集全部消息。"""
    messages: list[BaseMessage] = []
    seen_ids: set[str] = set()
    for msg_list in iter_state_message_lists(snapshot):
        for idx, msg in enumerate(msg_list):
            key = msg.id or f"{type(msg).__name__}:{idx}"
            if key in seen_ids:
                continue
            seen_ids.add(key)
            messages.append(msg)
    return messages


def _plan_fingerprint(plan: dict) -> tuple:
    """生成预览方案的结构指纹（总预算 + 各产品 ID 与单品预算），用于校验拒绝后方案是否真正调整。"""
    items = sorted(
        (item.get("product_id"), item.get("annual_premium_budget"))
        for item in (plan.get("items") or [])
    )
    return (plan.get("annual_premium_budget"), tuple(items))


async def setup_case_user(setup_mode: str) -> int:
    """为单条用例创建隔离临时用户并按前置模式写入初始方案/保单/理赔数据，返回 user_id。"""
    # 1. 每条用例均使用独立临时用户，彻底隔离开发演示账号数据。
    tag = uuid4().hex[:10]
    async with AsyncSessionFactory() as session:
        async with session.begin():
            user = User(
                username=f"eval_wf_{tag}",
                email=f"eval_wf_{tag}@example.com",
                password_hash="eval_placeholder",
                display_name="工作流评测用户",
                status="active",
            )
            session.add(user)
            await session.flush()

            # 2. 按场景预置初始保险方案（已投保项保护 / 投保状态查询）。
            if setup_mode == "seed_plan_with_insured_product_6_and_uninsured_10":
                plan = InsurancePlan(
                    user_id=user.id,
                    plan_name="评测初始组合方案",
                    summary="含已投保百万医疗险和未投保意外险",
                    annual_premium_budget=Decimal("500.00"),
                    status="applying",
                )
                session.add(plan)
                await session.flush()
                session.add_all([
                    InsurancePlanItem(
                        plan_id=plan.id,
                        product_id=6,
                        priority=1,
                        recommendation_reason="已投保百万医疗险",
                        annual_premium_budget=Decimal("350.00"),
                        status="insured",
                    ),
                    InsurancePlanItem(
                        plan_id=plan.id,
                        product_id=10,
                        priority=2,
                        recommendation_reason="待投保意外险",
                        annual_premium_budget=Decimal("150.00"),
                        status="uninsured",
                    ),
                ])
            elif setup_mode == "seed_uninsured_plan_with_product_6":
                plan = InsurancePlan(
                    user_id=user.id,
                    plan_name="评测待投保方案",
                    summary="待投保百万医疗险",
                    annual_premium_budget=Decimal("350.00"),
                    status="uninsured",
                )
                session.add(plan)
                await session.flush()
                session.add(
                    InsurancePlanItem(
                        plan_id=plan.id,
                        product_id=6,
                        priority=1,
                        recommendation_reason="待投保百万医疗险",
                        annual_premium_budget=Decimal("350.00"),
                        status="uninsured",
                    )
                )
            # 3. 预置单生效医疗险 + 已过期意外险及对应理赔记录，保证理赔场景可复现。
            elif setup_mode == "seed_policies_and_claims":
                active_policy = Policy(
                    user_id=user.id,
                    product_id=6,
                    policy_number=f"POL-EVAL-{tag}-0001",
                    status="active",
                    effective_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    expires_at=datetime(2027, 1, 1),
                    holder_name="测试投保人",
                    insured_name="测试被保人",
                    coverage_amount=Decimal("6000000.00"),
                    premium_amount=Decimal("350.00"),
                    payment_frequency="yearly",
                )
                expired_policy = Policy(
                    user_id=user.id,
                    product_id=10,
                    policy_number=f"POL-EVAL-{tag}-0002",
                    status="expired",
                    effective_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    expires_at=datetime(2025, 1, 1),
                    holder_name="测试投保人",
                    insured_name="测试被保人",
                    coverage_amount=Decimal("500000.00"),
                    premium_amount=Decimal("150.00"),
                    payment_frequency="yearly",
                )
                session.add_all([active_policy, expired_policy])
                await session.flush()
                session.add_all([
                    Claim(
                        user_id=user.id,
                        product_id=6,
                        policy_id=active_policy.id,
                        claim_number=f"CLM-EVAL-{tag}-0001",
                        claim_type="medical",
                        amount=Decimal("6800.00"),
                        description="急性肺炎住院医疗费用申请",
                        status="reviewing",
                    ),
                    Claim(
                        user_id=user.id,
                        product_id=10,
                        policy_id=expired_policy.id,
                        claim_number=f"CLM-EVAL-{tag}-0002",
                        claim_type="accident",
                        amount=Decimal("1200.00"),
                        description="意外扭伤门急诊费用已赔付",
                        status="paid",
                    ),
                ])
            # 4. 预置两份不同产品的生效医疗险，用于验证多保单歧义时先反问确认。
            elif setup_mode == "seed_two_active_medical_policies":
                session.add_all([
                    Policy(
                        user_id=user.id,
                        product_id=4,
                        policy_number=f"POL-EVAL-{tag}-0001",
                        status="active",
                        effective_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                        expires_at=datetime(2027, 1, 1),
                        holder_name="测试投保人",
                        insured_name="测试被保人",
                        coverage_amount=Decimal("4000000.00"),
                        premium_amount=Decimal("420.00"),
                        payment_frequency="yearly",
                    ),
                    Policy(
                        user_id=user.id,
                        product_id=6,
                        policy_number=f"POL-EVAL-{tag}-0002",
                        status="active",
                        effective_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
                        expires_at=datetime(2027, 2, 1),
                        holder_name="测试投保人",
                        insured_name="测试被保人",
                        coverage_amount=Decimal("6000000.00"),
                        premium_amount=Decimal("350.00"),
                        payment_frequency="yearly",
                    ),
                ])
            elif setup_mode != "clean_user":
                raise ValueError(f"未知的用例前置模式：{setup_mode}")

            return int(user.id)


async def cleanup_case_user(user_id: int) -> None:
    """清理临时评测用户及其产生的方案、试算、保单和理赔数据。"""
    async with AsyncSessionFactory() as session:
        async with session.begin():
            for model in (Claim, Policy, PremiumQuote, InsurancePlan):
                await session.execute(delete(model).where(model.user_id == user_id))
            await session.execute(delete(User).where(User.id == user_id))


async def check_turn_assertions(
    turn: dict,
    user_id: int,
    active_workflow: str | None,
    called_tools: list[str],
    artifact_fields: set[str],
    answer: str,
    pending_interrupt: dict | None,
    previous_plan: dict | None,
    all_messages: list[BaseMessage],
) -> list[str]:
    """逐项校验单轮工作流断言，返回所有未通过的失败原因列表。"""
    failures: list[str] = []
    called_set = set(called_tools)

    # 1. 意图、工具调用与中断状态校验。
    if "expect_intent" in turn and active_workflow != turn["expect_intent"]:
        failures.append(f"意图不符：期望 {turn['expect_intent']}，实际 {active_workflow}")

    missing_tools = [t for t in turn.get("expect_tools", []) if t not in called_set]
    if missing_tools:
        failures.append(f"缺少必调工具：{missing_tools}")

    forbidden_hits = [t for t in turn.get("forbid_tools", []) if t in called_set]
    if forbidden_hits:
        failures.append(f"误调禁止工具：{forbidden_hits}")

    has_interrupt = pending_interrupt is not None
    if "expect_interrupt" in turn and has_interrupt != turn["expect_interrupt"]:
        failures.append(f"中断状态不符：期望 {turn['expect_interrupt']}，实际 {has_interrupt}")

    # 2. 卡片 artifact 字段、回复关键词与条款引用合法性校验。
    missing_artifacts = [f for f in turn.get("expect_artifact_fields", []) if f not in artifact_fields]
    if missing_artifacts:
        failures.append(f"缺少卡片字段：{missing_artifacts}（实际 {sorted(artifact_fields)}）")

    keywords = turn.get("expect_response_contains_any")
    if keywords and not any(kw in answer for kw in keywords):
        failures.append(f"回复未包含任一期望关键词：{keywords}")

    if turn.get("assert_valid_citations"):
        source_index: dict[str, dict] = {}
        add_clause_sources_to_index(all_messages, source_index)
        cited = _extract_citations(answer)
        invalid = [cid for cid in cited if cid not in source_index]
        if not cited:
            failures.append("回复未保留合法 [C...] 条款来源角标")
        elif invalid:
            failures.append(f"存在非法/未溯源角标：{invalid}")

    # 3. HITL 预览方案结构校验（拒绝后变更、预算上限、已投保项保留）。
    plan_preview = (pending_interrupt or {}).get("plan") if isinstance(pending_interrupt, dict) else None
    if turn.get("assert_plan_changed"):
        if not isinstance(plan_preview, dict) or previous_plan is None:
            failures.append("缺少新旧预览方案，无法校验拒绝后重算是否变更")
        elif _plan_fingerprint(plan_preview) == _plan_fingerprint(previous_plan):
            failures.append("拒绝后重新提交的方案与原方案产品/预算完全一致")

    if "assert_max_total_budget" in turn:
        budget_raw = plan_preview.get("annual_premium_budget") if isinstance(plan_preview, dict) else None
        if budget_raw is None:
            failures.append("预览方案缺少总预算字段")
        elif Decimal(str(budget_raw)) > Decimal(str(turn["assert_max_total_budget"])):
            failures.append(
                f"预览总预算超限：{budget_raw} > {turn['assert_max_total_budget']}"
            )

    if "assert_keep_product_ids" in turn:
        preview_ids = {
            item.get("product_id")
            for item in ((plan_preview or {}).get("items") or [])
            if isinstance(item, dict)
        }
        missing_ids = [pid for pid in turn["assert_keep_product_ids"] if pid not in preview_ids]
        if missing_ids:
            failures.append(f"预览方案未保留指定产品 ID：{missing_ids}")

    # 4. 数据库落库与已投保项状态校验。
    if (
        turn.get("assert_db_plan_saved")
        or turn.get("assert_db_plan_not_saved")
        or turn.get("assert_db_keeps_insured_product_ids")
    ):
        async with AsyncSessionFactory() as session:
            groups = await InsurancePlanRepository(session).list_owned_with_items(user_id)
        latest_items = groups[0][1] if groups else []

        if turn.get("assert_db_plan_saved") and not latest_items:
            failures.append("数据库中未查到已保存的有效保险方案及方案项")

        if turn.get("assert_db_plan_not_saved") and groups:
            failures.append("用户已取消保存，但数据库中仍存在方案记录")

        if "assert_db_keeps_insured_product_ids" in turn:
            insured_ids = {item.product_id for item, _ in latest_items if item.status == "insured"}
            missing_insured = [
                pid for pid in turn["assert_db_keeps_insured_product_ids"] if pid not in insured_ids
            ]
            if missing_insured:
                failures.append(f"落库方案丢失已投保产品 ID：{missing_insured}")

    return failures


async def run_single_case(agent, case: dict) -> dict:
    """在独立会话与隔离用户下运行单条多轮工作流剧本，并在结束时清理临时数据。"""
    user_id = await setup_case_user(case["setup"])
    thread_id = str(uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": user_id}}

    seen_msg_ids: set[str] = set()
    previous_plan: dict | None = None
    turn_results: list[dict] = []
    case_started = perf_counter()

    try:
        for turn_idx, turn in enumerate(case["turns"], start=1):
            turn_input = turn["input"]
            turn_started = perf_counter()

            # 1. 提交审批决策前确认存在待处理中断，避免状态不匹配导致误判。
            before_snapshot = await agent.aget_state(config, subgraphs=True)
            before_interrupt = extract_pending_interrupt(before_snapshot)

            if "decision" in turn_input:
                if before_interrupt is None:
                    turn_results.append({
                        "turn": turn_idx,
                        "input_type": "decision",
                        "passed": False,
                        "latency_ms": 0.0,
                        "failures": ["上一轮未产生待审批中断，无法提交审批决策"],
                    })
                    break
                graph_input = Command(resume=turn_input["decision"])
            else:
                if before_interrupt is not None:
                    turn_results.append({
                        "turn": turn_idx,
                        "input_type": "message",
                        "passed": False,
                        "latency_ms": 0.0,
                        "failures": ["存在未处理的待审批中断，无法直接发送普通消息"],
                    })
                    break
                graph_input = {"messages": [HumanMessage(content=turn_input["message"], id=str(uuid4()))]}

            # 2. 执行完整编排图，并读取包含子图在内的最新状态快照。
            await agent.ainvoke(graph_input, config=config)
            latency_ms = round((perf_counter() - turn_started) * 1000, 1)

            snapshot = await agent.aget_state(config, subgraphs=True)
            all_messages = _collect_unique_messages(snapshot)
            new_messages = []
            for idx, msg in enumerate(all_messages):
                key = msg.id or f"{type(msg).__name__}:{idx}"
                if key not in seen_msg_ids:
                    seen_msg_ids.add(key)
                    new_messages.append(msg)

            # 3. 提取本轮新增的工具调用、artifact 卡片字段、最终回复文本和中断数据。
            called_tools = [
                call["name"]
                for msg in new_messages
                if isinstance(msg, AIMessage)
                for call in (msg.tool_calls or [])
            ]
            artifact_fields = {
                field
                for msg in new_messages
                if isinstance(msg, ToolMessage)
                and msg.status == "success"
                and isinstance(msg.artifact, dict)
                for field, value in msg.artifact.items()
                if value
            }
            answer = "\n".join(
                msg.text.strip()
                for msg in new_messages
                if isinstance(msg, AIMessage) and not msg.tool_calls and msg.text and msg.text.strip()
            )
            pending_interrupt = extract_pending_interrupt(snapshot)
            active_workflow = snapshot.values.get("active_workflow")

            # 4. 逐项校验本轮断言，并缓存预览方案供下一轮拒绝重算对比。
            failures = await check_turn_assertions(
                turn=turn,
                user_id=user_id,
                active_workflow=active_workflow,
                called_tools=called_tools,
                artifact_fields=artifact_fields,
                answer=answer,
                pending_interrupt=pending_interrupt,
                previous_plan=previous_plan,
                all_messages=all_messages,
            )
            if isinstance(pending_interrupt, dict) and isinstance(pending_interrupt.get("plan"), dict):
                previous_plan = pending_interrupt["plan"]

            turn_results.append({
                "turn": turn_idx,
                "input_type": "decision" if "decision" in turn_input else "message",
                "active_workflow": active_workflow,
                "called_tools": called_tools,
                "artifact_fields": sorted(artifact_fields),
                "has_interrupt": pending_interrupt is not None,
                "plan_preview": (pending_interrupt or {}).get("plan"),
                "answer_preview": answer[:300],
                "latency_ms": latency_ms,
                "passed": not failures,
                "failures": failures,
            })
    finally:
        await cleanup_case_user(user_id)

    total_latency_ms = round((perf_counter() - case_started) * 1000, 1)
    case_passed = len(turn_results) == len(case["turns"]) and all(t["passed"] for t in turn_results)
    result = {
        "id": case["id"],
        "scenario": case["scenario"],
        "setup": case["setup"],
        "note": case.get("note", ""),
        "turns_total": len(case["turns"]),
        "turns_passed": sum(t["passed"] for t in turn_results),
        "passed": case_passed,
        "latency_ms": total_latency_ms,
        "turns": turn_results,
    }
    logger.info(
        "工作流用例完成",
        id=case["id"],
        passed=case_passed,
        turns=f"{result['turns_passed']}/{result['turns_total']}",
        latency_ms=total_latency_ms,
    )
    return result


async def run_workflow_eval(cases: list[dict]) -> dict:
    """初始化完整多子图 Agent，控制并发运行全部工作流用例并汇总核心指标。"""
    agent = await init_insurance_agent(MemorySaver())
    semaphore = asyncio.Semaphore(CASE_CONCURRENCY)

    async def _guarded(case: dict) -> dict:
        async with semaphore:
            return await run_single_case(agent, case)

    results = await asyncio.gather(*(_guarded(case) for case in cases))
    turn_latencies = [t["latency_ms"] for r in results for t in r["turns"] if t["latency_ms"] > 0]
    case_latencies = [r["latency_ms"] for r in results]
    total_turns = sum(r["turns_total"] for r in results)
    passed_turns = sum(r["turns_passed"] for r in results)

    summary = {
        "total_cases": len(results),
        "passed_cases": sum(r["passed"] for r in results),
        "case_pass_rate": round(sum(r["passed"] for r in results) / len(results), 4) if results else 0.0,
        "total_turns": total_turns,
        "passed_turns": passed_turns,
        "turn_pass_rate": round(passed_turns / total_turns, 4) if total_turns else 0.0,
        "avg_case_latency_ms": round(sum(case_latencies) / len(case_latencies), 1) if case_latencies else 0.0,
        "avg_turn_latency_ms": round(sum(turn_latencies) / len(turn_latencies), 1) if turn_latencies else 0.0,
        "p95_turn_latency_ms": _percentile(turn_latencies, 0.95),
    }
    return {"summary": summary, "results": results}


def render_markdown(report: dict) -> str:
    """将工作流端到端评测汇总、分用例明细与失败诊断渲染为 Markdown 报告。"""
    meta = report["meta"]
    s = report["summary"]

    lines = [
        "# 端到端多轮工作流与工具编排评测报告",
        "",
        f"- 评测时间：`{meta['evaluated_at']}`",
        f"- 对话模型：`{meta['chat_model']}` ｜ 路由模型：`{meta['intent_model']}`",
        f"- 数据集：`{meta['dataset']}`（v{meta['dataset_version']}，共 {s['total_cases']} 条剧本 / {s['total_turns']} 轮交互）",
        "",
        "## 1. 总体指标",
        "",
        "| 指标 | 结果 |",
        "| --- | --- |",
        f"| 剧本端到端通过率（Case Pass Rate） | **{s['case_pass_rate']:.1%}** ({s['passed_cases']}/{s['total_cases']}) |",
        f"| 单轮断言通过率（Turn Pass Rate） | **{s['turn_pass_rate']:.1%}** ({s['passed_turns']}/{s['total_turns']}) |",
        f"| 单剧本平均耗时 | {s['avg_case_latency_ms']} ms |",
        f"| 单轮平均 / P95 耗时 | {s['avg_turn_latency_ms']} ms / {s['p95_turn_latency_ms']} ms |",
        "",
        "## 2. 分用例执行结果",
        "",
        "| ID | 场景 | 状态 | 轮次通过 | 总耗时 | 覆盖工具链路 |",
        "| --- | --- | --- | ---: | ---: | --- |",
    ]
    for r in report["results"]:
        status = "PASS" if r["passed"] else "FAIL"
        tools_chain = " -> ".join(
            f"T{t['turn']}:{'/'.join(t.get('called_tools') or ['无'])}" for t in r["turns"]
        )
        lines.append(
            f"| `{r['id']}` | `{r['scenario']}` | **{status}** | {r['turns_passed']}/{r['turns_total']} "
            f"| {r['latency_ms']} ms | `{tools_chain}` |"
        )

    failures = [r for r in report["results"] if not r["passed"]]
    lines.extend(["", f"## 3. 未通过用例明细（{len(failures)} 条）", ""])
    if not failures:
        lines.append("全部工作流端到端用例通过。")
    else:
        for r in failures:
            lines.append(f"### `{r['id']}`（{r['scenario']}）")
            lines.append("")
            for t in r["turns"]:
                if t["passed"]:
                    continue
                lines.append(
                    f"- **第 {t['turn']} 轮**（`{t['input_type']}`，工具：`{t.get('called_tools', [])}`，"
                    f"卡片：`{t.get('artifact_fields', [])}`，中断：`{t.get('has_interrupt')}`）："
                    f"{'；'.join(t['failures'])}"
                )
            lines.append("")

    return "\n".join(lines) + "\n"


async def main(case_ids: list[str] | None = None) -> None:
    """加载工作流数据集、执行端到端评测、保存报告并释放连接资源。"""
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    if case_ids:
        target = set(case_ids)
        cases = [c for c in cases if c["id"] in target]
        if not cases:
            raise SystemExit(f"未匹配到指定用例 ID：{case_ids}")

    init_rag()
    try:
        eval_result = await run_workflow_eval(cases)
        report = {
            "meta": {
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
                "chat_model": settings.llm.chat_model,
                "intent_model": settings.llm.intent_model,
                "dataset": DATASET_PATH.name,
                "dataset_version": dataset.get("version", "1.0"),
            },
            **eval_result,
        }

        if not case_ids:
            REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            JSON_REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            MD_REPORT_PATH.write_text(render_markdown(report), encoding="utf-8")
            logger.info("工作流评测完成", report=str(MD_REPORT_PATH), **report["summary"])
        else:
            logger.info("指定工作流用例评测完成", case_ids=case_ids, **report["summary"])
            print(render_markdown(report))
    finally:
        await close_rag()
        await close_database()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="运行端到端多轮工作流与工具编排评测")
    parser.add_argument("--case-id", action="append", help="仅运行指定用例 ID（可多次传入）")
    args = parser.parse_args()
    asyncio.run(main(case_ids=args.case_id))
