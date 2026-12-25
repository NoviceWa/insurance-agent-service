from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PricingSchemaResponse(BaseModel):
    """6.4 查询产品保费试算模板响应"""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    product_id: int
    scenario: str
    schema_version: str
    # 从 ORM 的 schema_json 读取，序列化输出给前端时字段名自动变成 "schema"
    schema_data: dict[str, Any] = Field(
        validation_alias="schema_json",
        serialization_alias="schema",
    )


class PremiumCalculateRequest(BaseModel):
    """7.1 保费试算请求"""

    product_id: int | None = None
    scenario: str = "premium_by_coverage"
    answers: dict[str, Any] = Field(default_factory=dict)


class PremiumBreakdownItem(BaseModel):
    """保费明细项"""

    item: str
    name: str
    premium: Decimal
    source: dict[str, Any] = Field(default_factory=dict)


class PremiumCalculateResponse(BaseModel):
    """7.1 保费试算报价单响应"""

    quote_id: UUID
    product_id: int
    plan_code: str
    pricing_mode: str = "mock_adapter"
    annual_premium: Decimal
    payment_frequency: str = "annual"
    breakdown: list[PremiumBreakdownItem]
    warnings: list[str] = Field(default_factory=list)
    expires_at: datetime