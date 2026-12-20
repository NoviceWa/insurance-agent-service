from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product.models import Product
from app.modules.product.repository import ProductRepository
from app.modules.product.schemas import ProductResponse


class ProductService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = ProductRepository(session)

    async def list_products(
        self,
        category: str | None = None,
    ) -> list[Product]:
        return await self.repository.find_by_category(category)

    async def list_candidates(
        self,
        categories: list[str],
        premium_min: Decimal | None = None,
        limit_per_category: int = 5,
    ) -> list[Product]:
        """按险种与最低保费上限查询候选产品（每个险种最多返回 limit_per_category 条）。"""
        if not categories or limit_per_category <= 0:
            return []
        return await self.repository.find_candidates(
            categories=categories,
            premium_min=premium_min,
            limit_per_category=limit_per_category,
        )


    
    