# 意图路由评测报告

- 评测时间：`2026-12-16T11:32:42.051432+00:00`
- 模型：`Qwen/Qwen3.5-9B`
- 数据集：`intent_routing.json`（v1.1，共 22 条）

## 1. 核心指标

| 指标 | 结果 |
| --- | --- |
| 意图准确率（Intent Accuracy） | **100.0%** (22/22) |
| 寒暄规则判定准确率 | **100.0%** (22/22) |
| 综合通过率（意图 + 规则） | **100.0%** (22/22) |
| Macro-F1 | **1.0000** |
| LLM 路由平均 / P95 耗时 | 1356.6 ms / 1726.5 ms |

## 2. 分意图指标

| 意图 | 样本数 | 预测数 | 命中 | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `recommendation_plan` | 8 | 8 | 8 | 100.00% | 100.00% | 1.0000 |
| `claim` | 4 | 4 | 4 | 100.00% | 100.00% | 1.0000 |
| `chitchat` | 4 | 4 | 4 | 100.00% | 100.00% | 1.0000 |
| `human_handoff` | 4 | 4 | 4 | 100.00% | 100.00% | 1.0000 |
| `fallback` | 2 | 2 | 2 | 100.00% | 100.00% | 1.0000 |

## 3. 混淆矩阵（行=期望，列=预测）

| 期望 \ 预测 | `recommendation_plan` | `claim` | `chitchat` | `human_handoff` | `fallback` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `recommendation_plan` | 8 | 0 | 0 | 0 | 0 |
| `claim` | 0 | 4 | 0 | 0 | 0 |
| `chitchat` | 0 | 0 | 4 | 0 | 0 |
| `human_handoff` | 0 | 0 | 0 | 4 | 0 |
| `fallback` | 0 | 0 | 0 | 0 | 2 |

## 4. 分场景通过率

| 场景 | 通过 / 总数 | 准确率 |
| --- | ---: | ---: |
| `policy_vs_product` | 4/4 | 100.0% |
| `ellipsis_followup` | 3/3 | 100.0% |
| `chitchat_emotion` | 1/1 | 100.0% |
| `chitchat_daily` | 1/1 | 100.0% |
| `chitchat_to_business` | 1/1 | 100.0% |
| `social_rule_hit` | 1/1 | 100.0% |
| `social_rule_bypass` | 2/2 | 100.0% |
| `human_explicit` | 1/1 | 100.0% |
| `human_complaint` | 1/1 | 100.0% |
| `human_high_risk` | 1/1 | 100.0% |
| `fallback_gibberish` | 1/1 | 100.0% |
| `fallback_ambiguous` | 1/1 | 100.0% |
| `human_implicit_complaint` | 1/1 | 100.0% |
| `plan_vs_policy_check` | 1/1 | 100.0% |
| `plan_vs_policy_switch` | 1/1 | 100.0% |
| `claim_to_new_product_clause` | 1/1 | 100.0% |

## 5. 未通过用例明细（0 条）

全部用例通过，无错题。
