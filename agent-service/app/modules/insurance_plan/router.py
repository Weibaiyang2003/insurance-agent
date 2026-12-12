from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from app.modules.auth.security import get_current_user_id

from .schemas import InsurancePlanListResponse, InsurancePlanResponse, InsurancePlanSaveRequest
from .service import InsurancePlanService


router = APIRouter(prefix="/api/v1/insurance-plans", tags=["保险方案"])


# 封装通用的依赖项

def get_service(session: AsyncSession = Depends(get_session)) -> InsurancePlanService:
    return InsurancePlanService(session)


@router.get("", response_model=InsurancePlanListResponse)
async def list_plans(
    user_id: int = Depends(get_current_user_id),
    service: InsurancePlanService = Depends(get_service),
):
    """查询当前用户保存的全部保险方案。"""
    return InsurancePlanListResponse(items=await service.list_plans(user_id))


@router.get("/current", response_model=InsurancePlanResponse)
async def get_current_plan(
    user_id: int = Depends(get_current_user_id),
    service: InsurancePlanService = Depends(get_service),
):
    """查询最近一份尚未全部投保的方案，没有当前方案时返回 404。"""
    return await service.get_current_plan(user_id)


@router.put("/current", response_model=InsurancePlanResponse)
async def save_current_plan(
    request: InsurancePlanSaveRequest,
    user_id: int = Depends(get_current_user_id),
    service: InsurancePlanService = Depends(get_service),
):
    """创建或更新当前用户的保险方案及方案项。"""
    return await service.save_current_plan(user_id, request)


@router.get("/{plan_id}", response_model=InsurancePlanResponse)
async def get_plan(
    plan_id: UUID,
    user_id: int = Depends(get_current_user_id),
    service: InsurancePlanService = Depends(get_service),
):
    """查询当前用户指定的保险方案详情。"""
    return await service.get_plan(user_id, plan_id)


@router.patch("/{plan_id}/items/{item_id}/insured", response_model=InsurancePlanResponse)
async def mark_item_insured(
    plan_id: UUID,
    item_id: UUID,
    user_id: int = Depends(get_current_user_id),
    service: InsurancePlanService = Depends(get_service),
):
    """标记方案项已投保，幂等生成教学保单，并返回完整方案。"""
    return await service.mark_item_insured(user_id, plan_id, item_id)

    

