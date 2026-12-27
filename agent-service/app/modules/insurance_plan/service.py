from datetime import datetime, timedelta, timezone
from decimal import Decimal
import secrets
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.insurance_plan.exceptions import (
    InsurancePlanNotFoundError,
    PlanItemNotFoundError,
)
from app.modules.insurance_plan.models import InsurancePlan, InsurancePlanItem
from app.modules.insurance_plan.repository import InsurancePlanRepository
from app.modules.insurance_plan.schemas import (
    InsurancePlanCreate,
    InsurancePlanUpsert,
)
from app.modules.policy.models import Policy


class InsurancePlanService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = InsurancePlanRepository(session)

    async def create_plan(
        self,
        user_id: int,
        data: InsurancePlanCreate,
    ) -> UUID:
        try:
            plan = await self.repository.create(
                user_id=user_id,
                data=data,
            )
            await self.session.commit()
            return plan.id
        except Exception:
            await self.session.rollback()
            raise

    async def list_plans(self, user_id: int) -> list[InsurancePlan]:
        """查询当前用户的全部保险方案"""
        return await self.repository.list_by_user(user_id)

    async def get_current_plan(self, user_id: int) -> InsurancePlan:
        """查询当前未全部投保的保险方案"""
        plan = await self.repository.find_current_by_user(user_id)
        if plan is None:
            raise InsurancePlanNotFoundError
        return plan

    async def save_current_plan(
        self,
        user_id: int,
        data: InsurancePlanUpsert,
    ) -> InsurancePlan:
        """创建或更新当前用户的保险方案"""
        async with self.session.begin():
            plan = await self.repository.upsert_current(user_id, data)
            plan_id = plan.id

        # 事务提交后重新预加载一次，确保 items、product 和时间戳完整可读
        refreshed = await self.repository.find_owned(plan_id, user_id)
        if refreshed is None:
            raise InsurancePlanNotFoundError
        return refreshed

    async def get_plan(self, user_id: int, plan_id: UUID) -> InsurancePlan:
        """按 ID 查询保险方案详情"""
        plan = await self.repository.find_owned(plan_id, user_id)
        if plan is None:
            raise InsurancePlanNotFoundError
        return plan

    async def mark_item_insured(
        self,
        user_id: int,
        plan_id: UUID,
        item_id: UUID,
    ) -> InsurancePlan:
        """标记方案项已投保、重算方案状态并同步生成沙箱保单"""
        async with self.session.begin():
            plan = await self.repository.find_owned(plan_id, user_id, for_update=True)
            if plan is None:
                raise PlanItemNotFoundError

            target_item = next(
                (item for item in plan.items if item.id == item_id),
                None,
            )
            if target_item is None:
                raise PlanItemNotFoundError

            # 幂等保护：如果该方案项已投保，不再重复生成保单；
            # 若用户通过其他方案已持有该产品的生效中保单，仅同步方案项状态为 insured，避免跨方案重复出单。
            if target_item.status != "insured":
                active_product_ids = await self.repository.find_active_policy_product_ids(
                    user_id,
                    [target_item.product_id],
                )
                target_item.status = "insured"
                plan.status = (
                    "insured"
                    if all(item.status == "insured" for item in plan.items)
                    else "applying"
                )
                if target_item.product_id not in active_product_ids:
                    policy = self._build_demo_policy(user_id, plan, target_item)
                    try:
                        # 使用 SAVEPOINT 保护插入：若跨方案并发撞上 uk_policies_user_product_active，
                        # 仅回滚重复插单，保留外层方案项状态同步（实现跨方案并发幂等）。
                        async with self.session.begin_nested():
                            await self.repository.add_policy(policy)
                    except IntegrityError:
                        pass

        refreshed = await self.repository.find_owned(plan_id, user_id)
        if refreshed is None:
            raise InsurancePlanNotFoundError
        return refreshed

    @staticmethod
    def _build_demo_policy(
        user_id: int,
        plan: InsurancePlan,
        item: InsurancePlanItem,
    ) -> Policy:
        """根据已投保的方案项构造沙箱承保保单"""
        now = datetime.now(timezone.utc)
        suffix = secrets.token_hex(4).upper()
        date_str = now.strftime("%Y%m%d")

        profile = plan.insured_profile or {}
        insured_name = str(profile.get("name") or profile.get("insured_name") or "默认被保人")
        product = item.product
        premium = item.annual_premium_budget or (
            product.min_premium if product and product.min_premium is not None else Decimal("1000.00")
        )
        coverage = Decimal("500000.00")

        return Policy(
            user_id=user_id,
            product_id=item.product_id,
            policy_number=f"POL-{date_str}-{suffix}",
            application_no=f"APP-{date_str}-{suffix}",
            status="active",
            effective_at=now,
            expires_at=now + timedelta(days=365),
            holder_name=insured_name,
            insured_name=insured_name,
            insured_id_no_masked="110101********1234",
            insured_phone="138****8000",
            coverage_amount=coverage,
            premium_amount=premium,
            payment_frequency="annual",
            beneficiary={"type": "statutory", "name": "法定受益人"},
            policy_snapshot={
                "plan_id": str(plan.id),
                "plan_item_id": str(item.id),
                "product_name": product.name if product else "",
                "category": product.category if product else "",
                "clause_name": product.clause_name if product else "",
                "insurer": product.insurer if product else "",
            },
            coverage_snapshot={
                "coverage_amount": str(coverage),
                "annual_premium": str(premium),
            },
            paid_at=now,
            issued_at=now,
        )