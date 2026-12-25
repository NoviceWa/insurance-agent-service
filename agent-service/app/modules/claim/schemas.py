from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ClaimPolicySummary(BaseModel):
    """理赔记录内嵌的精简保单信息"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    policy_number: str


class ClaimResponse(BaseModel):
    """理赔详情响应（10.1 列表项与 10.2 详情共用）"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: int
    policy_id: UUID | None = None
    claim_number: str
    claim_type: str
    amount: Decimal | None = None
    description: str | None = None
    status: str
    status_message: str
    policy: ClaimPolicySummary | None = None
    submitted_at: datetime
    updated_at: datetime


class ClaimListResponse(BaseModel):
    """理赔记录列表响应（10.1 返回 {"items": [...]}）"""

    items: list[ClaimResponse]


class ClaimGuideStep(BaseModel):
    """理赔流程步骤"""

    title: str
    description: str


class ClaimGuideMaterial(BaseModel):
    """理赔材料清单项"""

    name: str
    required: bool
    remark: str


class ClaimGuideResponse(BaseModel):
    """10.4 理赔指引响应"""

    policy_id: UUID
    product_id: int
    product_name: str
    download_uri: str
    steps: list[ClaimGuideStep]
    materials: list[ClaimGuideMaterial]
    notes: list[str]