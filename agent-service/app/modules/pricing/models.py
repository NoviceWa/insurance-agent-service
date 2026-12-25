from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, Numeric, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, CreateAtMixin, UpdateAtMixin
from app.modules.product.models import Product  # noqa: F401


class ProductPricingSchema(Base, CreateAtMixin):
    """产品保费试算模板（注意：无 updated_at）"""

    __tablename__ = "product_pricing_schemas"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("products.id"),
    )
    scenario: Mapped[str] = mapped_column(String(80), default="premium_by_coverage")
    schema_version: Mapped[str] = mapped_column(String(80))
    schema_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    schema_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="active")
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductPricingBinding(Base, CreateAtMixin, UpdateAtMixin):
    """产品保费试算适配器绑定"""

    __tablename__ = "product_pricing_bindings"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("products.id"),
    )
    pricing_schema_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_pricing_schemas.id"),
    )
    adapter_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    external_product_code: Mapped[str | None] = mapped_column(String(120))
    api_code: Mapped[str | None] = mapped_column(String(120))
    field_mapping: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    response_mapping: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    mock_config: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), default="active")


class PremiumQuote(Base, CreateAtMixin):
    """保费试算报价单记录（注意：无 updated_at）"""

    __tablename__ = "premium_quotes"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("products.id"),
    )
    request_params: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    result: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    total_premium: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    pricing_mode: Mapped[str] = mapped_column(String(30), default="mock_adapter")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    pricing_schema_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_pricing_schemas.id"),
    )
    schema_version: Mapped[str | None] = mapped_column(String(80))
    adapter_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    answers: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    external_request: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    external_response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)