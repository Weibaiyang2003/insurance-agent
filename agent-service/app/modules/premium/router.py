from typing import Annotated

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from app.modules.auth.security import get_optional_user_id
from .schemas import PremiumCalculateRequest, PremiumCalculateResponse
from .service import PremiumService


router = APIRouter(prefix="/api/v1/premium", tags=["保费试算"])

# 通用依赖项
def get_premium_service(session: AsyncSession = Depends(get_session)) -> PremiumService:
    return PremiumService(session)


@router.post("/calculate", response_model=PremiumCalculateResponse)
async def calculate_premium(
    request: PremiumCalculateRequest,
    # 允许匿名
    user_id: int|None = Depends(get_optional_user_id),
    service: PremiumService = Depends(get_premium_service),
):
    """按产品生效模板执行教学保费试算，可不登录访问。"""
    return await service.calculate(request, user_id)
