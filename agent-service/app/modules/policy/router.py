from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from app.modules.auth.security import get_current_user_id

from .schemas import PolicyListResponse, PolicyResponse, PolicyStatusFilter
from .service import PolicyService


router = APIRouter(prefix="/api/v1/policies", tags=["保单"])


def get_service(session: AsyncSession = Depends(get_session)) -> PolicyService:
    return PolicyService(session)


@router.get("", response_model=PolicyListResponse)
async def list_policies(
    user_id: int = Depends(get_current_user_id),
    status: PolicyStatusFilter = Query(default="active", description="保单状态，传 all 查询全部"),
    service: PolicyService = Depends(get_service),
) -> PolicyListResponse:
    """查询当前用户的保单列表。"""
    return PolicyListResponse(items=await service.list_policies(user_id, status))


@router.get("/{policy_id}", response_model=PolicyResponse)
async def get_policy(
    policy_id: UUID,
    user_id: int = Depends(get_current_user_id),
    service: PolicyService = Depends(get_service),
) -> PolicyResponse:
    """查询当前用户的指定保单详情。"""
    return await service.get_policy(user_id, policy_id)
