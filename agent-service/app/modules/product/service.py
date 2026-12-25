from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product.models import Product
from app.modules.product.repository import ProductRepository
from app.modules.product.exceptions import ProductNotFoundError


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

    async def get_product(self, product_id: int) -> Product:
        """按 ID 查询产品详情，不存在时抛出 404"""
        product = await self.repository.find_by_id(product_id)
        if product is None:
            raise ProductNotFoundError
        return product

    async def search_products(
        self,
        keyword: str | None = None,
    ) -> list[Product]:
        """按关键词搜索在售产品；未传关键词或模糊未命中时，兜底返回全部在售产品"""
        cleaned = (keyword or "").strip()
        if cleaned:
            matched = await self.repository.search_by_keyword(cleaned)
            if matched:
                return matched
        return await self.repository.find_by_category(None)
    