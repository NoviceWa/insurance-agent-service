from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.claim.models import Claim


class ClaimRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_by_user(
        self,
        user_id: int,
        policy_id: UUID | None = None,
        status: str | None = None,
    ) -> list[Claim]:
        """10.1 按用户、保单 ID、理赔状态查询理赔记录列表"""
        conditions = [Claim.user_id == user_id]
        if policy_id is not None:
            conditions.append(Claim.policy_id == policy_id)
        if status:
            conditions.append(Claim.status == status)

        result = await self.session.scalars(
            select(Claim)
            .where(*conditions)
            .options(selectinload(Claim.policy))
            .order_by(Claim.submitted_at.desc())
        )
        return list(result.all())

    async def find_owned(
        self,
        claim_id: UUID,
        user_id: int,
    ) -> Claim | None:
        """10.2 按理赔 ID 与归属用户查询理赔详情"""
        return await self.session.scalar(
            select(Claim)
            .where(
                Claim.id == claim_id,
                Claim.user_id == user_id,
            )
            .options(selectinload(Claim.policy))
        )