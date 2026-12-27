from decimal import Decimal
from types import SimpleNamespace

from app.modules.pricing.service import PricingService


def test_find_missing_required_keys_rejects_none_and_whitespace_but_accepts_zero() -> None:
    schema_json = {
        "fields": [
            {"key": "insured.age", "required": True},
            {"key": "insured.name", "required": True},
            {"key": "deductible", "required": True},
            {"key": "remark", "required": False},
        ]
    }
    missing = PricingService._find_missing_required_keys(
        schema_json,
        {
            "insured.age": None,
            "insured.name": "   ",
            "deductible": 0,  # 数值 0 合法，不能被误判为缺失
        },
    )
    assert missing == ["insured.age", "insured.name"]


def test_resolve_base_premium_priority() -> None:
    binding_with_mock = SimpleNamespace(mock_config={"base_premium": "880.50"})
    binding_empty = SimpleNamespace(mock_config={})

    assert PricingService._resolve_base_premium(
        binding_with_mock, Decimal("300.00")
    ) == Decimal("880.50")
    assert PricingService._resolve_base_premium(
        binding_empty, Decimal("300.00")
    ) == Decimal("300.00")
    assert PricingService._resolve_base_premium(binding_empty, None) == Decimal("500.00")


def test_estimate_annual_premium_four_factors_clamping_and_half_up_rounding() -> None:
    # 1000 * 1.9(46岁) * 1.4(无社保) * 2.0(60万/30万) * 1.5(plus档) = 7980.00
    exact = PricingService._estimate_annual_premium(
        base_premium=Decimal("1000.00"),
        plan_code="plus",
        answers={
            "insured.age": 46,
            "insured.social_security": "no",
            "coverage.coverage_amount": 600000,
        },
    )
    assert exact == Decimal("7980.00")

    # 保额缩放下限 0.5x 与上限 4.0x 夹紧
    low_clamped = PricingService._estimate_annual_premium(
        base_premium=Decimal("1000.00"),
        plan_code="basic",
        answers={"insured.age": 25, "coverage.coverage_amount": 10000},
    )
    high_clamped = PricingService._estimate_annual_premium(
        base_premium=Decimal("1000.00"),
        plan_code="basic",
        answers={"insured.age": 25, "coverage.coverage_amount": 9000000},
    )
    assert low_clamped == Decimal("500.00")
    assert high_clamped == Decimal("4000.00")

    # ROUND_HALF_UP 四舍五入精度：333.33 * 1.35 = 449.9955 -> 450.00
    rounded = PricingService._estimate_annual_premium(
        base_premium=Decimal("333.33"),
        plan_code="basic",
        answers={"insured.age": 35},
    )
    assert rounded == Decimal("450.00")
