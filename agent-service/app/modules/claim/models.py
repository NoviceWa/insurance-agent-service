from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import Base, UpdateAtMixin
from app.modules.auth.models import User  # noqa: F401
from app.modules.policy.models import Policy
from app.modules.product.models import Product  # noqa: F401

CLAIM_STATUS_MESSAGES: dict[str, str] = {
    "submitted": "理赔申请已提交，等待保险公司受理",
    "reviewing": "保险公司正在审核材料，可能要求补充资料",
    "approved": "理赔审核已通过，等待打款",
    "rejected": "理赔申请未通过审核，请查看拒赔原因或联系客服",
    "paid": "理赔款已支付至指定账户",
}


class Claim(Base, UpdateAtMixin):
    """理赔记录表模型（注意：表里是 submitted_at，没有 created_at）"""

    __tablename__ = "claims"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
    )
    product_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("products.id"),
    )
    policy_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("policies.id"),
    )
    claim_number: Mapped[str] = mapped_column(String(60), unique=True)
    claim_type: Mapped[str] = mapped_column(String(50))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(30),
        default="submitted",
        server_default="submitted",
    )
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    policy: Mapped[Policy | None] = relationship("Policy")

    @property
    def status_message(self) -> str:
        """根据理赔状态自动映射中文状态说明，供响应 Schema 直接读取"""
        return CLAIM_STATUS_MESSAGES.get(self.status, "理赔处理中")