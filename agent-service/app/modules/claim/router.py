from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user_id
from app.infra.database import get_session
from app.modules.claim.schemas import (
    ClaimGuideResponse,
    ClaimListResponse,
    ClaimResponse,
)
from app.modules.claim.service import ClaimService

router = APIRouter(prefix="/api/v1", tags=["理赔接口"])


def get_claim_service(
    session: AsyncSession = Depends(get_session),
) -> ClaimService:
    return ClaimService(session)


@router.get("/claims", response_model=ClaimListResponse)
async def list_claims(
    user_id: Annotated[int, Depends(get_current_user_id)],
    policy_id: UUID | None = Query(default=None, description="按保单 ID 过滤"),
    status: str | None = Query(default=None, description="按理赔状态过滤"),
    service: ClaimService = Depends(get_claim_service),
):
    """10.1 查询理赔记录列表"""
    claims = await service.list_claims(
        user_id=user_id,
        policy_id=policy_id,
        status=status,
    )
    return {"items": claims}


@router.get("/claims/{claim_id}", response_model=ClaimResponse)
async def get_claim(
    claim_id: UUID,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: ClaimService = Depends(get_claim_service),
):
    """10.2 查询理赔详情"""
    return await service.get_claim(user_id, claim_id)


@router.get("/claim-guides/application-form")
async def download_application_form():
    """10.3 下载理赔申请表 PDF（免登录，静态路由必须写在 /{policy_id} 前面）"""
    form_path = ClaimService.get_application_form_path()
    return FileResponse(
        path=form_path,
        media_type="application/pdf",
        filename="claim-application-form.pdf",
    )


@router.get("/claim-guides/{policy_id}", response_model=ClaimGuideResponse)
async def get_claim_guide(
    policy_id: UUID,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: ClaimService = Depends(get_claim_service),
):
    """10.4 查询理赔指引"""
    return await service.get_claim_guide(user_id, policy_id)