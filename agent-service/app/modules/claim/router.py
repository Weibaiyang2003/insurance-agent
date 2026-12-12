from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from app.modules.auth.security import get_current_user_id

from .schemas import ClaimGuideResponse, ClaimListResponse, ClaimResponse, ClaimStatus
from .service import ClaimService


claims_router = APIRouter(prefix="/api/v1/claims", tags=["理赔"])
claim_guides_router = APIRouter(prefix="/api/v1/claim-guides", tags=["理赔指引"])


def get_service(session: AsyncSession = Depends(get_session)) -> ClaimService:
    return ClaimService(session)


@claims_router.get("", response_model=ClaimListResponse)
async def list_claims(
    user_id: int = Depends(get_current_user_id),
    policy_id: UUID | None = Query(default=None),
    status: ClaimStatus | None = Query(default=None),
    service: ClaimService = Depends(get_service),
) -> ClaimListResponse:
    """查询当前用户的理赔列表。"""
    return ClaimListResponse(items=await service.list_claims(user_id, policy_id, status))


@claims_router.get("/{claim_id}", response_model=ClaimResponse)
async def get_claim(
    claim_id: UUID,
    user_id: int = Depends(get_current_user_id),
    service: ClaimService = Depends(get_service),
) -> ClaimResponse:
    """查询当前用户的指定理赔记录。"""
    return await service.get_claim(user_id, claim_id)


# 固定路径放在保单 ID 路径之前，浏览器可以直接打开下载地址。
@claim_guides_router.get(
    "/application-form",
    response_class=FileResponse,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def download_application_form(service: ClaimService = Depends(get_service),) -> FileResponse:
    return FileResponse(
        service.get_application_form_path(),
        media_type="application/pdf",
        filename="claim-application-form.pdf",
    )


@claim_guides_router.get("/{policy_id}", response_model=ClaimGuideResponse)
async def get_claim_guide(
    policy_id: UUID,
    user_id:int = Depends(get_current_user_id),
    service: ClaimService = Depends(get_service),
) -> ClaimGuideResponse:
    """按当前用户的保单查询理赔指引。"""
    return await service.get_claim_guide(user_id, policy_id)
