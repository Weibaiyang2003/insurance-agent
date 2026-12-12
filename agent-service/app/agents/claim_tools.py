import json
from uuid import UUID

from langchain.tools import tool
from langchain_core.runnables import RunnableConfig

from app.core.exceptions import ApplicationError
from app.infra.database import AsyncSessionFactory
from app.modules.claim.schemas import ClaimStatus
from app.modules.claim.service import ClaimService
from app.modules.policy.exceptions import PolicyNotFound
from app.modules.policy.schemas import PolicyStatusFilter
from app.modules.policy.service import PolicyService


MISSING_USER = "当前会话缺少用户信息，无法查询。请重新打开会话后再试。"
INVALID_POLICY_ID = "保单 ID 格式不正确，请先调用 list_my_policies 获取真实保单 ID。"


@tool(response_format="content_and_artifact")
async def list_my_policies(
    config: RunnableConfig, status: PolicyStatusFilter = "all"
) -> tuple[str, dict]:
    """查询当前用户的保单。可按状态筛选，默认返回全部保单，包括已过期的保单。"""
    # LangChain 注入运行配置，用户 ID 不属于工具调用参数。
    user_id = (config.get("configurable") or {}).get("user_id")
    if user_id is None:
        return MISSING_USER, {}

    try:
        async with AsyncSessionFactory() as session:
            policies = await PolicyService(session).list_policies(user_id, status)
    except ApplicationError as exc:
        return f"查询保单失败：{exc.message}", {}

    if not policies:
        return "当前用户没有符合条件的保单记录。", {}

    # 模型只看摘要，完整保单留给前端卡片。
    policies_data = [policy.model_dump(mode="json") for policy in policies]
    summaries = [
        {
            "policy_id": policy["id"],
            "policy_number": policy["policy_number"],
            "product_id": policy["product_id"],
            "product_name": policy["product"]["name"],
            "category": policy["product"]["category"],
            "status": policy["status"],
            "effective_at": policy["effective_at"],
            "expires_at": policy["expires_at"],
            "premium_amount": policy["premium_amount"],
            "insured_name": policy["insured_name"],
        }
        for policy in policies_data
    ]
    return json.dumps(summaries, ensure_ascii=False), {"policies": policies_data}


@tool
async def list_my_claims(
    config: RunnableConfig, policy_id: str | None = None, status: ClaimStatus | None = None
) -> str:
    """查询当前用户的理赔记录和进度。可按保单 UUID 或理赔状态筛选。"""
    user_id = (config.get("configurable") or {}).get("user_id")
    if user_id is None:
        return MISSING_USER

    try:
        parsed_policy_id = UUID(policy_id) if policy_id is not None else None
    except ValueError:
        return INVALID_POLICY_ID

    try:
        async with AsyncSessionFactory() as session:
            claims = await ClaimService(session).list_claims(user_id, parsed_policy_id, status)
    except ApplicationError as exc:
        return f"查询理赔记录失败：{exc.message}"

    if not claims:
        return "当前没有查询到符合条件的理赔记录。"

    summaries = []
    for claim in claims:
        fields = claim.model_dump(mode="json", exclude={"id", "user_id", "product_id", "policy"})
        summaries.append({
            "claim_id": str(claim.id),
            "policy_number": claim.policy.policy_number if claim.policy is not None else None,
            **fields,
        })
    return json.dumps(summaries, ensure_ascii=False)


@tool
async def get_claim_guide(policy_id: str, config: RunnableConfig) -> str:
    """查询本人指定保单的理赔步骤、材料和申请表链接。policy_id 必须是保单UUID。"""
    user_id = (config.get("configurable") or {}).get("user_id")
    if user_id is None:
        return MISSING_USER

    try:
        parsed_policy_id = UUID(policy_id)
    except ValueError:
        return INVALID_POLICY_ID

    try:
        async with AsyncSessionFactory() as session:
            guide = await ClaimService(session).get_claim_guide(user_id, parsed_policy_id)
    except PolicyNotFound:
        return "没有找到您名下的这份保单，请先调用 list_my_policies 确认保单 ID。"
    except ApplicationError as exc:
        return f"查询理赔指引失败：{exc.message}"

    return guide.model_dump_json()
