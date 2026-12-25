from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PolicyProductSummary(BaseModel):
    """保单内嵌的精简产品信息"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    category: str


class PolicyResponse(BaseModel):
    """保单详情响应（9.1 列表项与 9.2 详情共用）"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: int
    product_id: int
    policy_number: str
    application_no: str | None = None
    status: str
    effective_at: datetime | None = None
    expires_at: datetime | None = None
    holder_name: str | None = None
    insured_name: str | None = None
    insured_id_no_masked: str | None = None
    insured_phone: str | None = None
    coverage_amount: Decimal | None = None
    premium_amount: Decimal | None = None
    payment_frequency: str | None = None
    beneficiary: dict[str, Any] | list[Any] | None = None
    policy_snapshot: dict[str, Any] = Field(default_factory=dict)
    coverage_snapshot: dict[str, Any] = Field(default_factory=dict)
    paid_at: datetime | None = None
    issued_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    product: PolicyProductSummary | None = None


class PolicyListResponse(BaseModel):
    """保单列表响应（9.1 返回 {"items": [...]}）"""

    items: list[PolicyResponse]