from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product.models import Product

from .exceptions import PolicyNotFound
from .models import Policy
from .repository import PolicyRepository
from .schemas import PolicyProductSummary, PolicyResponse, PolicyStatusFilter


class PolicyService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = PolicyRepository(session)

    @staticmethod
    def _build_policy_response(policy: Policy, product: Product) -> PolicyResponse:
        return PolicyResponse(
            id=policy.id,
            user_id=policy.user_id,
            product_id=policy.product_id,
            policy_number=policy.policy_number,
            application_no=policy.application_no,
            status=policy.status,
            effective_at=policy.effective_at,
            expires_at=policy.expires_at,
            holder_name=policy.holder_name,
            insured_name=policy.insured_name,
            insured_id_no_masked=policy.insured_id_no_masked,
            insured_phone=policy.insured_phone,
            coverage_amount=policy.coverage_amount,
            premium_amount=policy.premium_amount,
            payment_frequency=policy.payment_frequency,
            beneficiary=policy.beneficiary,
            policy_snapshot=policy.policy_snapshot,
            coverage_snapshot=policy.coverage_snapshot,
            paid_at=policy.paid_at,
            issued_at=policy.issued_at,
            created_at=policy.created_at,
            updated_at=policy.updated_at,
            product=PolicyProductSummary.model_validate(product),
        )

    async def list_policies(
        self, user_id: int, status: PolicyStatusFilter = "active"
    ) -> list[PolicyResponse]:
        async with self.session.begin():
            rows = await self.repository.list_owned_with_products(user_id, status)
            return [self._build_policy_response(policy, product) for policy, product in rows]

    async def get_policy(self, user_id: int, policy_id: UUID) -> PolicyResponse:
        async with self.session.begin():
            row = await self.repository.get_owned_with_product(user_id, policy_id)
            if row is None:
                raise PolicyNotFound()
            return self._build_policy_response(*row)
