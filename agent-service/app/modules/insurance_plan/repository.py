from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.insurance_plan.models import (
    InsurancePlan,
    InsurancePlanItem,
)
from app.modules.insurance_plan.schemas import (
    InsurancePlanCreate,
    InsurancePlanItemCreate,
    InsurancePlanItemUpsert,
    InsurancePlanUpsert,
)
from app.modules.policy.models import Policy


class InsurancePlanRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _plan_load_options():
        """统一预加载方案项及其关联产品，避免异步懒加载报错与 N+1 查询"""
        return (
            selectinload(InsurancePlan.items).selectinload(
                InsurancePlanItem.product
            ),
        )

    @staticmethod
    def _calc_annual_budget(
        items: list[InsurancePlanItemCreate] | list[InsurancePlanItemUpsert],
    ) -> Decimal | None:
        item_budgets = [
            item.annual_premium_budget
            for item in items
            if item.annual_premium_budget is not None
        ]
        return sum(item_budgets, Decimal("0")) if item_budgets else None

    @staticmethod
    def _calc_plan_status(items: list[InsurancePlanItem]) -> str:
        if items and all(item.status == "insured" for item in items):
            return "insured"
        if any(item.status == "insured" for item in items):
            return "applying"
        return "uninsured"

    async def find_active_policy_product_ids(
        self,
        user_id: int,
        product_ids: list[int],
    ) -> set[int]:
        """查询当前用户已有生效中保单的产品 ID 集合"""
        if not product_ids:
            return set()
        result = await self.session.scalars(
            select(Policy.product_id).where(
                Policy.user_id == user_id,
                Policy.status == "active",
                Policy.product_id.in_(product_ids),
            )
        )
        return set(result.all())

    async def create(
        self,
        user_id: int,
        data: InsurancePlanCreate,
    ) -> InsurancePlan:
        # 1.计算方案年缴总预算，并查询用户已生效保单以自动同步方案项投保状态
        annual_premium_budget = self._calc_annual_budget(data.items)
        active_product_ids = await self.find_active_policy_product_ids(
            user_id,
            [item.product_id for item in data.items],
        )

        plan_items = [
            InsurancePlanItem(
                product_id=item.product_id,
                priority=item.priority,
                recommendation_reason=item.recommendation_reason,
                annual_premium_budget=item.annual_premium_budget,
                status="insured" if item.product_id in active_product_ids else "uninsured",
            )
            for item in data.items
        ]

        # 2.保存保险方案与方案项（已持有生效保单的产品自动标记 insured，避免重复投保）
        plan = InsurancePlan(
            user_id=user_id,
            plan_name=data.plan_name,
            summary=data.summary,
            insured_profile=data.insured_profile,
            annual_premium_budget=annual_premium_budget,
            status=self._calc_plan_status(plan_items),
            items=plan_items,
        )
        self.session.add(plan)
        await self.session.flush()
        return plan

    async def list_by_user(self, user_id: int) -> list[InsurancePlan]:
        """查询当前用户的全部保险方案（按更新时间倒序）"""
        result = await self.session.scalars(
            select(InsurancePlan)
            .where(InsurancePlan.user_id == user_id)
            .options(*self._plan_load_options())
            .order_by(InsurancePlan.updated_at.desc())
        )
        return list(result.all())

    async def find_current_by_user(self, user_id: int) -> InsurancePlan | None:
        """查询当前用户最近使用且尚未全部投保的方案"""
        return await self.session.scalar(
            select(InsurancePlan)
            .where(
                InsurancePlan.user_id == user_id,
                InsurancePlan.status != "insured",
            )
            .options(*self._plan_load_options())
            .order_by(InsurancePlan.updated_at.desc())
            .limit(1)
        )

    async def find_owned(
        self,
        plan_id: UUID,
        user_id: int,
        *,
        for_update: bool = False,
    ) -> InsurancePlan | None:
        """按方案 ID 与归属用户查询方案详情；写操作可开启行级悲观锁"""
        stmt = (
            select(InsurancePlan)
            .where(
                InsurancePlan.id == plan_id,
                InsurancePlan.user_id == user_id,
            )
            .options(*self._plan_load_options())
        )
        if for_update:
            stmt = stmt.with_for_update()
        return await self.session.scalar(stmt)

    async def upsert_current(
        self,
        user_id: int,
        data: InsurancePlanUpsert,
    ) -> InsurancePlan:
        """创建或更新当前用户的保险方案及方案项"""
        annual_premium_budget = self._calc_annual_budget(data.items)
        plan = await self.find_current_by_user(user_id)
        active_product_ids = await self.find_active_policy_product_ids(
            user_id,
            [item.product_id for item in data.items],
        )

        new_items = [
            InsurancePlanItem(
                product_id=item.product_id,
                priority=item.priority,
                recommendation_reason=item.recommendation_reason,
                annual_premium_budget=item.annual_premium_budget,
                status="insured" if item.product_id in active_product_ids else "uninsured",
            )
            for item in data.items
        ]
        next_status = self._calc_plan_status(new_items)

        if plan is None:
            plan = InsurancePlan(
                user_id=user_id,
                plan_name=data.plan_name,
                summary=data.summary,
                insured_profile=data.insured_profile,
                annual_premium_budget=annual_premium_budget,
                status=next_status,
                items=new_items,
            )
            self.session.add(plan)
        else:
            plan.plan_name = data.plan_name
            plan.summary = data.summary
            plan.insured_profile = data.insured_profile
            plan.annual_premium_budget = annual_premium_budget
            plan.status = next_status
            # SQLAlchemy 替换新主键子集合时默认先 INSERT 后 DELETE，会触发 uk_insurance_plan_items_plan_product 唯一约束冲突；
            # 必须先 clear() + flush() 先行落库 DELETE 旧孤儿行，再写入新方案项。
            plan.items.clear()
            await self.session.flush()
            plan.items.extend(new_items)

        await self.session.flush()
        return plan

    async def add_policy(self, policy: Policy) -> Policy:
        """同步写入承保保单记录"""
        self.session.add(policy)
        await self.session.flush()
        return policy