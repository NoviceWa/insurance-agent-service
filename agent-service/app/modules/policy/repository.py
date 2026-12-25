from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.policy.models import Policy


class PolicyRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_by_user(
        self,
        user_id: int,
        status: str | None = "active",
    ) -> list[Policy]:
        """9.1 按用户和保单状态查询保单列表（status='all' 或 None 时查全部）"""
        conditions = [Policy.user_id == user_id]
        if status and status != "all":
            conditions.append(Policy.status == status)

        result = await self.session.scalars(
            select(Policy)
            .where(*conditions)
            .options(selectinload(Policy.product))
            .order_by(Policy.created_at.desc())
        )
        return list(result.all())

    async def find_owned(
        self,
        policy_id: UUID,
        user_id: int,
    ) -> Policy | None:
        """9.2 按保单 ID 与归属用户查询单张保单详情"""
        return await self.session.scalar(
            select(Policy)
            .where(
                Policy.id == policy_id,
                Policy.user_id == user_id,
            )
            .options(selectinload(Policy.product))
        )