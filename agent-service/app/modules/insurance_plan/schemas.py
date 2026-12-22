from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class InsurancePlanItemCreate(BaseModel):
    """保险方案项（Agent 工具创建方案时使用）"""

    product_id: int
    product_name: str = Field(description="产品的名称")  # 用于方案展示
    category: str = Field(description="产品的险种类型")  # 用于方案展示
    priority: int = Field(default=1, ge=1)
    recommendation_reason: str | None = None
    annual_premium_budget: Decimal | None = Field(default=None, ge=0, description="该产品的最低保费")


class InsurancePlanCreate(BaseModel):
    """保险方案（Agent 工具创建方案时使用）"""

    plan_name: str = Field(min_length=1, max_length=120)
    summary: str | None = None
    insured_profile: dict[str, Any] = Field(default_factory=dict)
    items: list[InsurancePlanItemCreate] = Field(min_length=1)


class InsurancePlanItemUpsert(BaseModel):
    """PUT /current 保存当前方案时的方案项请求"""

    product_id: int
    category: str
    priority: int = Field(default=1, ge=1)
    recommendation_reason: str | None = None
    annual_premium_budget: Decimal | None = Field(default=None, ge=0)


class InsurancePlanUpsert(BaseModel):
    """PUT /current 保存当前方案请求"""

    plan_name: str = Field(min_length=1, max_length=120)
    summary: str | None = None
    budget_note: str | None = None
    insured_profile: dict[str, Any] = Field(default_factory=dict)
    items: list[InsurancePlanItemUpsert] = Field(min_length=1)


class PlanProductSummary(BaseModel):
    """方案项内嵌的精简产品信息"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    category: str


class InsurancePlanItemResponse(BaseModel):
    """保险方案项响应"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    plan_id: UUID
    product_id: int
    category: str
    priority: int
    recommendation_reason: str | None = None
    annual_premium_budget: Decimal | None = None
    status: str
    product: PlanProductSummary | None = None


class InsurancePlanResponse(BaseModel):
    """保险方案详情响应（8.2 / 8.3 / 8.4 / 8.5 共用）"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: int
    plan_name: str
    summary: str | None = None
    budget_note: str | None = None
    insured_profile: dict[str, Any] = Field(default_factory=dict)
    status: str
    annual_premium_budget: Decimal | None = None
    version: int = 1
    created_at: datetime
    updated_at: datetime
    items: list[InsurancePlanItemResponse] = Field(default_factory=list)


class InsurancePlanListResponse(BaseModel):
    """保险方案列表响应（8.1 返回 {"items": [...]}）"""

    items: list[InsurancePlanResponse]