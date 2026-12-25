from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.pricing.models import (
    PremiumQuote,
    ProductPricingBinding,
    ProductPricingSchema,
)


class PricingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_active_schema(
        self,
        product_id: int,
        scenario: str = "premium_by_coverage",
    ) -> ProductPricingSchema | None:
        """6.4 查询指定产品当前生效中的保费试算模板"""
        return await self.session.scalar(
            select(ProductPricingSchema)
            .where(
                ProductPricingSchema.product_id == product_id,
                ProductPricingSchema.scenario == scenario,
                ProductPricingSchema.status == "active",
            )
            .order_by(
                ProductPricingSchema.activated_at.desc(),
                ProductPricingSchema.created_at.desc(),
            )
            .limit(1)
        )

    async def find_active_binding(
        self,
        product_id: int,
        pricing_schema_id: UUID,
    ) -> ProductPricingBinding | None:
        """7.1 查询指定产品与模板对应的生效试算绑定"""
        return await self.session.scalar(
            select(ProductPricingBinding)
            .where(
                ProductPricingBinding.product_id == product_id,
                ProductPricingBinding.pricing_schema_id == pricing_schema_id,
                ProductPricingBinding.status == "active",
            )
            .order_by(ProductPricingBinding.updated_at.desc())
            .limit(1)
        )

    async def add_quote(self, quote: PremiumQuote) -> PremiumQuote:
        """7.1 写入保费试算报价单并 flush"""
        self.session.add(quote)
        await self.session.flush()
        return quote