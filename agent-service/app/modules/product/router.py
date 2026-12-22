from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from app.modules.product.schemas import ProductResponse
from app.modules.product.service import ProductService

router = APIRouter(prefix="/api/v1/products", tags=["products"])


def get_product_service(
    session: AsyncSession = Depends(get_session),
) -> ProductService:
    return ProductService(session)


@router.get("", response_model=list[ProductResponse])
async def list_products(
    category: str | None = None,
    service: ProductService = Depends(get_product_service),
) -> list[ProductResponse]:
    """查询产品列表"""
    return await service.list_products(category)


@router.get("/candidates", response_model=list[ProductResponse])
async def list_candidate_products(
    categories: Annotated[list[str], Query(min_length=1)],
    premium_min: Decimal | None = Query(default=None, gt=0),
    limit_per_category: int = Query(default=5, ge=1, le=20),
    service: ProductService = Depends(get_product_service),
) -> list[ProductResponse]:
    """查询推荐候选产品"""
    return await service.list_candidates(
        categories=categories,
        premium_min=premium_min,
        limit_per_category=limit_per_category,
    )


@router.get("/{product_id}", response_model=ProductResponse)
async def get_product(
    product_id: int,
    service: ProductService = Depends(get_product_service),
) -> ProductResponse:
    """查询产品详情"""
    return await service.get_product(product_id)