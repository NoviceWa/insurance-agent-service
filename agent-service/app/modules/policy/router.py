from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user_id
from app.infra.database import get_session
from app.modules.policy.schemas import PolicyListResponse, PolicyResponse
from app.modules.policy.service import PolicyService

router = APIRouter(prefix="/api/v1/policies", tags=["保单接口"])


def get_policy_service(
    session: AsyncSession = Depends(get_session),
) -> PolicyService:
    return PolicyService(session)


@router.get("", response_model=PolicyListResponse)
async def list_policies(
    user_id: Annotated[int, Depends(get_current_user_id)],
    status: str = Query(default="active", description="保单状态，传 all 查询全部"),
    service: PolicyService = Depends(get_policy_service),
):
    """9.1 查询保单列表"""
    policies = await service.list_policies(user_id, status=status)
    return {"items": policies}


@router.get("/{policy_id}", response_model=PolicyResponse)
async def get_policy(
    policy_id: UUID,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: PolicyService = Depends(get_policy_service),
):
    """9.2 查询保单详情"""
    return await service.get_policy(user_id, policy_id)