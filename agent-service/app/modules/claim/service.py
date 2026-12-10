from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.policy.exceptions import PolicyNotFound
from app.modules.policy.models import Policy
from app.modules.policy.repository import PolicyRepository

from .exceptions import ApplicationFormNotFound, ClaimNotFound
from .models import Claim
from .repository import ClaimRepository
from .schemas import (
    ClaimGuideMaterial,
    ClaimGuideResponse,
    ClaimGuideStep,
    ClaimPolicySummary,
    ClaimResponse,
    ClaimStatus,
)


APPLICATION_FORM_PATH = Path(__file__).resolve().parent / "assets" / "claim-application-form.pdf"

CLAIM_STATUS_MESSAGES = {
    "submitted": "理赔申请已提交，等待保险公司受理",
    "reviewing": "保险公司正在审核材料，可能要求补充资料",
    "approved": "理赔审核已通过，等待赔款支付",
    "rejected": "理赔申请未通过审核，请查看拒赔结论或联系承保公司",
    "paid": "理赔已完成赔付，款项已支付",
}

# 通用材料与各险种材料使用同样的「名称、是否必需、备注」三项。
COMMON_MATERIALS = (
    ("理赔申请书", True, "可下载教学版申请表参考填写。"),
    ("被保险人有效身份证件", True, "按承保公司要求提交证件资料。"),
    ("收款银行卡信息", True, "按承保公司要求提供账户信息。"),
)

CATEGORY_MATERIALS = {
    "medical": (
        ("病历", True, "提供与本次就医相关的病历。"),
        ("出院小结", False, "涉及住院时提供。"),
        ("费用发票与清单", True, "提供医疗费用票据和明细。"),
        ("医保结算单", False, "医疗费用经过医保结算时提供。"),
    ),
    "critical_illness": (
        ("专科重疾诊断证明", True, "由相应专科出具。"),
        ("病理或影像检查报告", False, "按所申请病种和承保公司要求提供。"),
        ("病历", True, "提供诊疗经过及相关住院记录。"),
    ),
    "accident": (
        ("意外事故证明", True, "按事故情况提供相关证明。"),
        ("门急诊或住院病历", True, "按实际就诊情况提供。"),
        ("医疗费用票据", False, "申请意外医疗费用赔付时提供。"),
    ),
    "life": (
        ("受益人身份及关系证明", True, "按申请事项提供受益人与被保险人的关系材料。"),
        ("医学死亡或全残鉴定证明", True, "按实际申请事项提供对应证明。"),
    ),
}


class ClaimService:
    def __init__(self, session: AsyncSession, application_form_path: Path | None = None) -> None:
        self.session = session
        self.repository = ClaimRepository(session)
        self.application_form_path = (
            APPLICATION_FORM_PATH if application_form_path is None else application_form_path
        )

    @staticmethod
    def _build_claim_response(claim: Claim, policy: Policy | None) -> ClaimResponse:
        return ClaimResponse(
            id=claim.id,
            user_id=claim.user_id,
            policy_id=claim.policy_id,
            product_id=claim.product_id,
            claim_number=claim.claim_number,
            claim_type=claim.claim_type,
            amount=claim.amount,
            description=claim.description,
            status=claim.status,
            status_message=CLAIM_STATUS_MESSAGES[claim.status],
            policy=ClaimPolicySummary.model_validate(policy) if policy is not None else None,
            submitted_at=claim.submitted_at,
            updated_at=claim.updated_at,
        )

    async def list_claims(
        self, user_id: int, policy_id: UUID | None = None, status: ClaimStatus | None = None
    ) -> list[ClaimResponse]:
        async with self.session.begin():
            rows = await self.repository.list_owned_with_policies(user_id, policy_id, status)
            return [self._build_claim_response(claim, policy) for claim, policy in rows]

    async def get_claim(self, user_id: int, claim_id: UUID) -> ClaimResponse:
        async with self.session.begin():
            row = await self.repository.get_owned_with_policy(user_id, claim_id)
            if row is None:
                raise ClaimNotFound()
            return self._build_claim_response(*row)

    def get_application_form_path(self) -> Path:
        if not self.application_form_path.is_file():
            raise ApplicationFormNotFound()
        return self.application_form_path

    async def get_claim_guide(self, user_id: int, policy_id: UUID) -> ClaimGuideResponse:
        async with self.session.begin():
            row = await PolicyRepository(self.session).get_owned_with_product(user_id, policy_id)
            if row is None:
                raise PolicyNotFound()
            policy, product = row
            insurer = product.insurer or "承保公司"

            materials = [
                ClaimGuideMaterial(name=name, required=required, remark=remark)
                for name, required, remark in COMMON_MATERIALS + CATEGORY_MATERIALS.get(product.category, ())
            ]
            notes = [
                "本商城不直接受理、审核或支付理赔。",
                "具体材料、时效和结论以承保公司要求为准。",
            ]
            if policy.status != "active":
                notes.append("请核对保单状态与出险时间，并向承保公司确认是否适用保障。")

            return ClaimGuideResponse(
                policy_id=policy.id,
                product_id=product.id,
                product_name=product.name,
                steps=[
                    ClaimGuideStep(
                        title="联系保险公司报案",
                        description=f"通过{insurer}官方渠道报案，准备保单号和出险信息。",
                    ),
                    ClaimGuideStep(
                        title="准备理赔材料",
                        description="按材料清单准备申请书、证件及与本次出险有关的证明。",
                    ),
                    ClaimGuideStep(
                        title="提交理赔申请",
                        description=f"按{insurer}要求提交申请和证明材料。",
                    ),
                    ClaimGuideStep(
                        title="跟进审核进度",
                        description="通过承保公司查询进度，收到补件通知后按要求补充资料。",
                    ),
                ],
                materials=materials,
                notes=notes,
            )
