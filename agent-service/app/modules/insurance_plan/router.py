from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user_id
from app.infra.database import get_session
from app.modules.insurance_plan.schemas import (
    InsurancePlanListResponse,
    InsurancePlanResponse,
    InsurancePlanUpsert,
)
from app.modules.insurance_plan.service import InsurancePlanService

router = APIRouter(prefix="/api/v1/insurance-plans", tags=["保险方案接口"])


def get_insurance_plan_service(
    session: AsyncSession = Depends(get_session),
) -> InsurancePlanService:
    return InsurancePlanService(session)


@router.get("", response_model=InsurancePlanListResponse)
async def list_insurance_plans(
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: InsurancePlanService = Depends(get_insurance_plan_service),
):
    """8.1 查询保险方案列表"""
    plans = await service.list_plans(user_id)
    return {"items": plans}


@router.get("/current", response_model=InsurancePlanResponse)
async def get_current_insurance_plan(
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: InsurancePlanService = Depends(get_insurance_plan_service),
):
    """8.2 查询当前保险方案"""
    return await service.get_current_plan(user_id)


@router.put("/current", response_model=InsurancePlanResponse)
async def save_current_insurance_plan(
    data: InsurancePlanUpsert,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: InsurancePlanService = Depends(get_insurance_plan_service),
):
    """8.3 保存当前保险方案"""
    return await service.save_current_plan(user_id, data)


@router.get("/{plan_id}", response_model=InsurancePlanResponse)
async def get_insurance_plan(
    plan_id: UUID,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: InsurancePlanService = Depends(get_insurance_plan_service),
):
    """8.4 按 ID 查询保险方案"""
    return await service.get_plan(user_id, plan_id)


@router.patch(
    "/{plan_id}/items/{item_id}/insured",
    response_model=InsurancePlanResponse,
)
async def mark_plan_item_insured(
    plan_id: UUID,
    item_id: UUID,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: InsurancePlanService = Depends(get_insurance_plan_service),
):
    """8.5 标记方案项已投保"""
    return await service.mark_item_insured(user_id, plan_id, item_id)