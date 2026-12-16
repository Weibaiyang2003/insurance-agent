"""运行意图路由评测集，输出准确率、分意图 F1、混淆矩阵与错题报告。"""

import asyncio
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from time import perf_counter

from app.agents.intent_router import router
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

EVAL_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVAL_DIR / "datasets" / "intent_routing.json"
REPORTS_DIR = EVAL_DIR / "reports"
JSON_REPORT_PATH = REPORTS_DIR / "routing_eval_latest.json"
MD_REPORT_PATH = REPORTS_DIR / "routing_eval_latest.md"

# 固定意图顺序，保证指标表和 5×5 混淆矩阵行列对齐。
INTENTS = ("recommendation_plan", "claim", "chitchat", "human_handoff", "fallback")
CONCURRENCY = 4


def build_context(previous_workflow: str, history: list[dict[str, str]]) -> str:
    """按 orchestrator.route_node 的线上格式拼接路由上下文。"""
    return f"上一轮的工作流（工作意图）：{previous_workflow}\n 最近历史对话的消息：{history}"


async def evaluate_case(case: dict, semaphore: asyncio.Semaphore) -> dict:
    """执行单条路由用例并记录预测结果、是否命中寒暄规则及耗时。"""
    context = build_context(case.get("previous_workflow", ""), case.get("history", []))

    async with semaphore:
        started = perf_counter()
        result = await router.route(case["query"], context)
        latency_ms = round((perf_counter() - started) * 1000, 1)

    # 1. 对齐线上逻辑：返回字符串代表命中寒暄规则，对应工作流归为 chitchat。
    if isinstance(result, str):
        predicted_intent = "chitchat"
        hit_social_rule = True
        reason = "命中寒暄规则短路返回"
    else:
        predicted_intent = result.intent
        hit_social_rule = False
        reason = result.reason

    # 2. 分别判定意图是否一致、寒暄规则触发是否符合预期。
    intent_ok = predicted_intent == case["expected_intent"]
    social_ok = hit_social_rule == case.get("expect_social_rule", False)

    return {
        "id": case["id"],
        "scenario": case["scenario"],
        "query": case["query"],
        "previous_workflow": case.get("previous_workflow", ""),
        "expected_intent": case["expected_intent"],
        "predicted_intent": predicted_intent,
        "expect_social_rule": case.get("expect_social_rule", False),
        "hit_social_rule": hit_social_rule,
        "intent_ok": intent_ok,
        "social_ok": social_ok,
        "passed": intent_ok and social_ok,
        "reason": reason,
        "latency_ms": latency_ms,
        "note": case.get("note", ""),
    }


def _percentile(values: list[float], ratio: float) -> float:
    """计算指定分位值（如 P95），空列表返回 0.0。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * ratio) - 1))
    return round(ordered[index], 1)


def compute_metrics(results: list[dict]) -> dict:
    """汇总总体准确率、寒暄规则准确率、分意图 P/R/F1、混淆矩阵、分场景统计与延迟。"""
    total = len(results)
    intent_correct = sum(r["intent_ok"] for r in results)
    social_correct = sum(r["social_ok"] for r in results)
    all_passed = sum(r["passed"] for r in results)

    # 1. 构建 5×5 混淆矩阵（行：期望意图，列：预测意图）。
    matrix = {expected: {pred: 0 for pred in INTENTS} for expected in INTENTS}
    for r in results:
        matrix[r["expected_intent"]][r["predicted_intent"]] += 1

    # 2. 计算每个意图的 Precision / Recall / F1 以及 Macro-F1。
    per_intent: dict[str, dict] = {}
    f1_list: list[float] = []
    for intent in INTENTS:
        tp = matrix[intent][intent]
        support = sum(matrix[intent].values())
        predicted = sum(matrix[row][intent] for row in INTENTS)
        precision = tp / predicted if predicted else 0.0
        recall = tp / support if support else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        per_intent[intent] = {
            "support": support,
            "predicted": predicted,
            "tp": tp,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        }
        if support > 0:
            f1_list.append(f1)

    # 3. 按场景统计通过率，方便定位薄弱边界场景。
    scenario_total: Counter[str] = Counter()
    scenario_pass: Counter[str] = Counter()
    for r in results:
        scenario_total[r["scenario"]] += 1
        if r["passed"]:
            scenario_pass[r["scenario"]] += 1

    by_scenario = {
        name: {
            "passed": scenario_pass[name],
            "total": count,
            "accuracy": round(scenario_pass[name] / count, 4),
        }
        for name, count in scenario_total.items()
    }

    # 4. 统计整体耗时与纯模型调用耗时（排除 0ms 规则短路，更真实反映 LLM 延迟）。
    all_latencies = [r["latency_ms"] for r in results]
    llm_latencies = [r["latency_ms"] for r in results if not r["hit_social_rule"]]

    return {
        "total": total,
        "intent_correct": intent_correct,
        "intent_accuracy": round(intent_correct / total, 4) if total else 0.0,
        "social_rule_correct": social_correct,
        "social_rule_accuracy": round(social_correct / total, 4) if total else 0.0,
        "all_passed": all_passed,
        "overall_pass_rate": round(all_passed / total, 4) if total else 0.0,
        "macro_f1": round(sum(f1_list) / len(f1_list), 4) if f1_list else 0.0,
        "avg_latency_ms": round(sum(all_latencies) / total, 1) if total else 0.0,
        "p95_latency_ms": _percentile(all_latencies, 0.95),
        "llm_avg_latency_ms": round(sum(llm_latencies) / len(llm_latencies), 1) if llm_latencies else 0.0,
        "llm_p95_latency_ms": _percentile(llm_latencies, 0.95),
        "per_intent": per_intent,
        "by_scenario": by_scenario,
        "confusion_matrix": matrix,
    }


def render_markdown(report: dict) -> str:
    """将评测汇总、混淆矩阵与错题明细渲染为 Markdown 报告。"""
    meta = report["meta"]
    m = report["metrics"]
    failures = [r for r in report["results"] if not r["passed"]]

    lines = [
        "# 意图路由评测报告",
        "",
        f"- 评测时间：`{meta['evaluated_at']}`",
        f"- 模型：`{meta['model']}`",
        f"- 数据集：`{meta['dataset']}`（v{meta['dataset_version']}，共 {m['total']} 条）",
        "",
        "## 1. 核心指标",
        "",
        "| 指标 | 结果 |",
        "| --- | --- |",
        f"| 意图准确率（Intent Accuracy） | **{m['intent_accuracy']:.1%}** ({m['intent_correct']}/{m['total']}) |",
        f"| 寒暄规则判定准确率 | **{m['social_rule_accuracy']:.1%}** ({m['social_rule_correct']}/{m['total']}) |",
        f"| 综合通过率（意图 + 规则） | **{m['overall_pass_rate']:.1%}** ({m['all_passed']}/{m['total']}) |",
        f"| Macro-F1 | **{m['macro_f1']:.4f}** |",
        f"| LLM 路由平均 / P95 耗时 | {m['llm_avg_latency_ms']} ms / {m['llm_p95_latency_ms']} ms |",
        "",
        "## 2. 分意图指标",
        "",
        "| 意图 | 样本数 | 预测数 | 命中 | Precision | Recall | F1 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for intent in INTENTS:
        item = m["per_intent"][intent]
        lines.append(
            f"| `{intent}` | {item['support']} | {item['predicted']} | {item['tp']} "
            f"| {item['precision']:.2%} | {item['recall']:.2%} | {item['f1']:.4f} |"
        )

    lines.extend([
        "",
        "## 3. 混淆矩阵（行=期望，列=预测）",
        "",
        "| 期望 \\ 预测 | " + " | ".join(f"`{i}`" for i in INTENTS) + " |",
        "| --- | " + " | ".join("---:" for _ in INTENTS) + " |",
    ])
    for expected in INTENTS:
        row = " | ".join(str(m["confusion_matrix"][expected][pred]) for pred in INTENTS)
        lines.append(f"| `{expected}` | {row} |")

    lines.extend([
        "",
        "## 4. 分场景通过率",
        "",
        "| 场景 | 通过 / 总数 | 准确率 |",
        "| --- | ---: | ---: |",
    ])
    for name, item in m["by_scenario"].items():
        lines.append(f"| `{name}` | {item['passed']}/{item['total']} | {item['accuracy']:.1%} |")

    lines.extend(["", f"## 5. 未通过用例明细（{len(failures)} 条）", ""])
    if not failures:
        lines.append("全部用例通过，无错题。")
    else:
        lines.extend([
            "| ID | 场景 | 期望 | 预测 | 寒暄规则(期望/实际) | Query | 模型理由 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ])
        for f in failures:
            lines.append(
                f"| `{f['id']}` | `{f['scenario']}` | `{f['expected_intent']}` | `{f['predicted_intent']}` "
                f"| {f['expect_social_rule']}/{f['hit_social_rule']} | {f['query']} | {f['reason']} |"
            )

    return "\n".join(lines) + "\n"


async def main() -> None:
    """加载路由评测集，并发执行评测并保存 JSON 明细与 Markdown 报告。"""
    # 1. 读取评测数据集。
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    cases = dataset["cases"]

    # 2. 限制并发批量执行路由预测。
    semaphore = asyncio.Semaphore(CONCURRENCY)
    results = await asyncio.gather(*(evaluate_case(case, semaphore) for case in cases))

    # 3. 汇总指标并落盘 JSON 与 Markdown 报告。
    metrics = compute_metrics(results)
    report = {
        "meta": {
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "model": settings.llm.intent_model,
            "dataset": DATASET_PATH.name,
            "dataset_version": dataset.get("version", "1.0"),
        },
        "metrics": metrics,
        "results": results,
    }

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    JSON_REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    MD_REPORT_PATH.write_text(render_markdown(report), encoding="utf-8")

    # 4. 在终端输出核心汇总与错题，方便快速回归查看。
    logger.info(
        "意图路由评测完成",
        model=settings.llm.intent_model,
        intent_accuracy=f"{metrics['intent_accuracy']:.1%}",
        overall_pass_rate=f"{metrics['overall_pass_rate']:.1%}",
        macro_f1=metrics["macro_f1"],
        llm_avg_ms=metrics["llm_avg_latency_ms"],
        llm_p95_ms=metrics["llm_p95_latency_ms"],
        report=str(MD_REPORT_PATH),
    )
    for item in results:
        if not item["passed"]:
            logger.warning(
                "路由未通过",
                id=item["id"],
                expected=item["expected_intent"],
                predicted=item["predicted_intent"],
                reason=item["reason"],
            )


if __name__ == "__main__":
    asyncio.run(main())
