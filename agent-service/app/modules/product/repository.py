from decimal import Decimal

from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product.models import Product


class ProductRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_by_category(
        self,
        category: str | None = None,
    ) -> list[Product]:
        # 1.组装查询条件
        # 1.1.默认只查询active状态的产品
        conditions = [Product.status == "active"]
        # 1.2.如果有category，则添加category过滤
        if category:
            conditions.append(Product.category == category)

        # 2.查询产品列表
        products = await self.session.scalars(
            select(Product)
            .where(*conditions)
            .order_by(Product.id.asc())
        )
        return list(products.all())

    async def query_by_category(
        self,
        category: str | None = None,
    ) -> list[Product]:
        return await self.find_by_category(category)

    async def find_candidates(
        self,
        categories: list[str],
        premium_min: Decimal | None = None,
        limit_per_category: int = 5,
    ) -> list[Product]:
        conditions = [
            Product.status == "active",
            Product.category.in_(categories),
        ]
        if premium_min is not None:
            conditions.append(Product.min_premium.is_not(None))
            conditions.append(Product.min_premium < premium_min)

        ranked = (
            select(
                Product.id.label("product_id"),
                func.row_number()
                .over(partition_by=Product.category, order_by=Product.id.asc())
                .label("rn"),
            )
            .where(*conditions)
            .subquery()
        )

        result = await self.session.scalars(
            select(Product)
            .join(ranked, Product.id == ranked.c.product_id)
            .where(ranked.c.rn <= limit_per_category)
            .order_by(Product.category.asc(), Product.id.asc())
        )
        return list(result.all())

    async def find_by_id(self, product_id: int) -> Product | None:
        """按产品 ID 查询单个在售产品"""
        return await self.session.scalar(
            select(Product).where(
                Product.id == product_id,
                Product.status == "active",
            )
        )

    async def search_by_keyword(
        self,
        keyword: str,
        limit: int = 10,
    ) -> list[Product]:
        """按关键词模糊搜索在售产品（匹配产品名称、条款名、承保公司）"""
        pattern = f"%{keyword.strip()}%"
        result = await self.session.scalars(
            select(Product)
            .where(
                Product.status == "active",
                or_(
                    Product.name.ilike(pattern),
                    Product.clause_name.ilike(pattern),
                    Product.insurer.ilike(pattern),
                ),
            )
            .order_by(Product.id.asc())
            .limit(limit)
        )
        return list(result.all())