from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.policy.models import Policy

from .models import Claim


class ClaimRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _select_owned_with_policy(user_id: int):
        # 保留没有关联保单的理赔记录，只返回同一用户的保单摘要。
        return (
            select(Claim, Policy)
            .outerjoin(Policy, and_(Policy.id == Claim.policy_id, Policy.user_id == Claim.user_id))
            .where(Claim.user_id == user_id)
        )

    async def list_owned_with_policies(
        self, user_id: int, policy_id: UUID | None = None, status: str | None = None
    ) -> list[tuple[Claim, Policy | None]]:
        stmt = self._select_owned_with_policy(user_id)
        if policy_id is not None:
            stmt = stmt.where(Claim.policy_id == policy_id)
        if status is not None:
            stmt = stmt.where(Claim.status == status)

        stmt = stmt.order_by(Claim.updated_at.desc(), Claim.submitted_at.desc(), Claim.id.desc())
        result = await self.session.execute(stmt)
        return [(claim, policy) for claim, policy in result.tuples()]

    async def get_owned_with_policy(
        self, user_id: int, claim_id: UUID
    ) -> tuple[Claim, Policy | None] | None:
        stmt = self._select_owned_with_policy(user_id).where(Claim.id == claim_id)
        result = await self.session.execute(stmt)
        row = result.tuples().one_or_none()
        if row is None:
            return None
        claim, policy = row
        return claim, policy
