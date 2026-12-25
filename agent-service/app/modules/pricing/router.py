from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from app.modules.pricing.schemas import (
    PremiumCalculateRequest,
    PremiumCalculateResponse,
    PricingSchemaResponse,
)
from app.modules.pricing.service import PricingService

router = APIRouter(prefix="/api/v1", tags=["保费试算接口"])


def get_pricing_service(
    session: AsyncSession = Depends(get_session),
) -> PricingService:
    return PricingService(session)


@router.get(
    "/products/{product_id}/pricing-schema",
    response_model=PricingSchemaResponse,
)
async def get_product_pricing_schema(
    product_id: int,
    scenario: str = Query(default="premium_by_coverage"),
    service: PricingService = Depends(get_pricing_service),
):
    """6.4 查询产品保费试算模板"""
    return await service.get_pricing_schema(product_id, scenario=scenario)


@router.post(
    "/premium/calculate",
    response_model=PremiumCalculateResponse,
)
async def calculate_premium(
    data: PremiumCalculateRequest,
    service: PricingService = Depends(get_pricing_service),
):
    """7.1 mock 保费试算"""
    return await service.calculate_premium(data)