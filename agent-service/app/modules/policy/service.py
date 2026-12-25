from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.policy.exceptions import PolicyNotFoundError
from app.modules.policy.models import Policy
from app.modules.policy.repository import PolicyRepository


class PolicyService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = PolicyRepository(session)

    async def list_policies(
        self,
        user_id: int,
        status: str = "active",
    ) -> list[Policy]:
        """9.1 查询当前用户的保单列表"""
        return await self.repository.list_by_user(user_id, status=status)

    async def get_policy(
        self,
        user_id: int,
        policy_id: UUID,
    ) -> Policy:
        """9.2 按 ID 查询当前用户的保单详情，不存在或非本人时抛出 404"""
        policy = await self.repository.find_owned(policy_id, user_id)
        if policy is None:
            raise PolicyNotFoundError
        return policy