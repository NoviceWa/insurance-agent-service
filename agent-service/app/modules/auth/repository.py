from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import User


class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_by_id(self, user_id: int) -> User | None:
        """按主键 ID 查询用户（refresh 接口校验用户是否存在及状态时使用）"""
        return await self.session.get(User, user_id)

    async def find_by_username_or_email(self, account: str) -> User | None:
        """按用户名或邮箱查询用户（登录接口支持用户名或邮箱登录）"""
        return await self.session.scalar(
            select(User).where(
                or_(User.username == account, User.email == account)
            )
        )

    async def exists_by_username_or_email(
        self,
        username: str,
        email: str,
    ) -> bool:
        """检查用户名或邮箱是否已被占用（只查 id，不拉整行数据）"""
        existing_id = await self.session.scalar(
            select(User.id)
            .where(or_(User.username == username, User.email == email))
            .limit(1)
        )
        return existing_id is not None

    async def add(self, user: User) -> User:
        """新增用户并 flush 获取数据库生成的自增 id（不在此处 commit）"""
        self.session.add(user)
        await self.session.flush()
        return user