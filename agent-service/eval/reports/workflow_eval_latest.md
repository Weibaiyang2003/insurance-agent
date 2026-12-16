# 端到端多轮工作流与工具编排评测报告

- 评测时间：`2026-12-16T11:35:22.801041+00:00`
- 对话模型：`XingChenAGI/Xing4.1-Preview` ｜ 路由模型：`Qwen/Qwen3.5-9B`
- 数据集：`workflow_e2e.json`（v1.2，共 10 条剧本 / 20 轮交互）

## 1. 总体指标

| 指标 | 结果 |
| --- | --- |
| 剧本端到端通过率（Case Pass Rate） | **100.0%** (10/10) |
| 单轮断言通过率（Turn Pass Rate） | **100.0%** (20/20) |
| 单剧本平均耗时 | 23361.3 ms |
| 单轮平均 / P95 耗时 | 11659.5 ms / 21885.5 ms |

## 2. 分用例执行结果

| ID | 场景 | 状态 | 轮次通过 | 总耗时 | 覆盖工具链路 |
| --- | --- | --- | ---: | ---: | --- |
| `wf-plan-001` | `plan_collect_interrupt_and_approve` | **PASS** | 3/3 | 41333.4 ms | `T1:无 -> T2:query_candidate_products/save_insurance_plan -> T3:无` |
| `wf-plan-002` | `plan_reject_replan_and_approve` | **PASS** | 3/3 | 38038.8 ms | `T1:query_candidate_products/save_insurance_plan -> T2:query_candidate_products/save_insurance_plan -> T3:无` |
| `wf-plan-003` | `plan_modify_keep_insured_items` | **PASS** | 2/2 | 25333.7 ms | `T1:get_current_insurance_plan/query_candidate_products/save_insurance_plan -> T2:无` |
| `wf-plan-004` | `plan_status_check_and_card_output` | **PASS** | 1/1 | 8041.3 ms | `T1:get_current_insurance_plan` |
| `wf-plan-005` | `plan_reject_and_cancel` | **PASS** | 2/2 | 22063.9 ms | `T1:query_candidate_products/save_insurance_plan -> T2:无` |
| `wf-pricing-001` | `pricing_schema_then_quote` | **PASS** | 2/2 | 24930.5 ms | `T1:query_candidate_products/get_product_pricing_schema/question -> T2:calculate_premium_quote` |
| `wf-claim-001` | `claim_policies_progress_and_guide` | **PASS** | 2/2 | 22727.8 ms | `T1:list_my_policies/list_my_claims -> T2:get_claim_guide` |
| `wf-claim-002` | `claim_policy_with_clause_citation` | **PASS** | 1/1 | 11562.9 ms | `T1:list_my_policies/retrieve_insurance_clause` |
| `wf-claim-003` | `claim_multi_policy_clarification` | **PASS** | 2/2 | 19712.9 ms | `T1:list_my_policies -> T2:retrieve_insurance_clause` |
| `wf-mixed-001` | `cross_subgraph_switch_advisor_to_claim` | **PASS** | 2/2 | 19867.6 ms | `T1:query_candidate_products/retrieve_insurance_clause -> T2:list_my_policies` |

## 3. 未通过用例明细（0 条）

全部工作流端到端用例通过。
