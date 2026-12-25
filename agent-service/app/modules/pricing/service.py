from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.pricing.exceptions import (
    InvalidPricingParamsError,
    MissingPricingParamsError,
    PricingBindingNotFoundError,
    PricingSchemaNotFoundError,
)
from app.modules.pricing.models import (
    PremiumQuote,
    ProductPricingBinding,
    ProductPricingSchema,
)
from app.modules.pricing.repository import PricingRepository
from app.modules.pricing.schemas import (
    PremiumBreakdownItem,
    PremiumCalculateRequest,
    PremiumCalculateResponse,
)
from app.modules.product.repository import ProductRepository


class PricingService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = PricingRepository(session)
        self.product_repository = ProductRepository(session)

    async def get_pricing_schema(
        self,
        product_id: int,
        scenario: str = "premium_by_coverage",
    ) -> ProductPricingSchema:
        """6.4 查询产品当前生效的保费试算模板"""
        schema_row = await self.repository.find_active_schema(
            product_id=product_id,
            scenario=scenario,
        )
        if schema_row is None:
            raise PricingSchemaNotFoundError
        return schema_row

    async def calculate_premium(
        self,
        data: PremiumCalculateRequest,
    ) -> PremiumCalculateResponse:
        """7.1 按模板校验参数、执行 mock 算价并保存报价单"""
        # 1. 基础校验：必须传 product_id
        if data.product_id is None:
            err = InvalidPricingParamsError()
            err.message = "product_id is required"
            raise err

        # 2. 查询生效中的试算模板与适配器绑定
        schema_row = await self.repository.find_active_schema(
            product_id=data.product_id,
            scenario=data.scenario,
        )
        if schema_row is None:
            raise PricingBindingNotFoundError

        binding = await self.repository.find_active_binding(
            product_id=data.product_id,
            pricing_schema_id=schema_row.id,
        )
        if binding is None:
            raise PricingBindingNotFoundError

        # 3. 根据模板 fields 动态校验必填试算参数
        missing_keys = self._find_missing_required_keys(
            schema_row.schema_json,
            data.answers,
        )
        if missing_keys:
            err = MissingPricingParamsError()
            err.message = f"缺少必填试算参数: {', '.join(missing_keys)}"
            raise err

        # 4. 计算 mock 保费与明细
        product = await self.product_repository.find_by_id(data.product_id)
        base_premium = self._resolve_base_premium(binding, product.min_premium if product else None)
        plan_code = str(data.answers.get("plan_code") or "basic")
        annual_premium = self._estimate_annual_premium(base_premium, plan_code, data.answers)

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(minutes=30)
        adapter_name = binding.external_product_code or binding.api_code or "mock_adapter"

        breakdown = [
            PremiumBreakdownItem(
                item="main",
                name=plan_code,
                premium=annual_premium,
                source={"adapter": adapter_name, "mode": "mock"},
            )
        ]
        warnings = ["当前保费为教学演示模拟试算结果，实际保费以保险公司核保出单为准。"]

        # 5. 将报价单落库到 premium_quotes，生成 quote_id
        result_snapshot = {
            "plan_code": plan_code,
            "annual_premium": str(annual_premium),
            "payment_frequency": "annual",
            "breakdown": [item.model_dump(mode="json") for item in breakdown],
            "warnings": warnings,
        }
        async with self.session.begin():
            quote = PremiumQuote(
                user_id=None,
                product_id=data.product_id,
                request_params=data.model_dump(mode="json"),
                result=result_snapshot,
                total_premium=annual_premium,
                pricing_mode="mock_adapter",
                expires_at=expires_at,
                pricing_schema_id=schema_row.id,
                schema_version=schema_row.schema_version,
                adapter_id=binding.adapter_id,
                answers=data.answers,
                external_request=data.answers,
                external_response=result_snapshot,
            )
            await self.repository.add_quote(quote)
            quote_id = quote.id

        return PremiumCalculateResponse(
            quote_id=quote_id,
            product_id=data.product_id,
            plan_code=plan_code,
            pricing_mode="mock_adapter",
            annual_premium=annual_premium,
            payment_frequency="annual",
            breakdown=breakdown,
            warnings=warnings,
            expires_at=expires_at,
        )

    @staticmethod
    def _find_missing_required_keys(
        schema_json: dict[str, Any],
        answers: dict[str, Any],
    ) -> list[str]:
        """遍历模板 fields，找出 answers 中缺失的必填字段"""
        missing: list[str] = []
        for field in schema_json.get("fields", []):
            if not isinstance(field, dict) or not field.get("required"):
                continue
            key = field.get("key")
            if not key:
                continue
            value = answers.get(key)
            if value is None or (isinstance(value, str) and not value.strip()):
                missing.append(str(key))
        return missing

    @staticmethod
    def _resolve_base_premium(
        binding: ProductPricingBinding,
        min_premium: Decimal | None,
    ) -> Decimal:
        mock_config = binding.mock_config or {}
        raw_base = mock_config.get("base_premium")
        if raw_base is not None:
            return Decimal(str(raw_base))
        if min_premium is not None:
            return min_premium
        return Decimal("500.00")

    @staticmethod
    def _estimate_annual_premium(
        base_premium: Decimal,
        plan_code: str,
        answers: dict[str, Any],
    ) -> Decimal:
        """按年龄、社保、保额、计划档位计算教学模拟年缴保费"""
        factor = Decimal("1.0")

        # 1. 年龄系数
        raw_age = answers.get("insured.age")
        if raw_age is not None:
            try:
                age = int(raw_age)
                if age > 60:
                    factor *= Decimal("2.6")
                elif age > 45:
                    factor *= Decimal("1.9")
                elif age > 30:
                    factor *= Decimal("1.35")
            except (TypeError, ValueError):
                pass

        # 2. 社保系数（无社保通常费率更高）
        social_security = str(answers.get("insured.social_security", "")).lower()
        if social_security in {"no", "false", "0", "none"}:
            factor *= Decimal("1.4")

        # 3. 保额系数（以 30 万为基准按比例缩放，限制在 0.5x ~ 4.0x）
        raw_coverage = answers.get("coverage.coverage_amount")
        if raw_coverage is not None:
            try:
                ratio = Decimal(str(raw_coverage)) / Decimal("300000")
                ratio = max(Decimal("0.5"), min(ratio, Decimal("4.0")))
                factor *= ratio
            except Exception:
                pass

        # 4. 计划档位系数
        plan_lower = plan_code.lower()
        if plan_lower in {"plus", "premium", "pro"}:
            factor *= Decimal("1.5")
        elif plan_lower == "standard":
            factor *= Decimal("1.2")

        return (base_premium * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)