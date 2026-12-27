from collections.abc import AsyncIterator
from decimal import Decimal
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.rate_limit import _SLIDING_WINDOW_LUA
from app.modules.auth.models import User
from app.modules.insurance_plan.models import InsurancePlanItem
from app.modules.insurance_plan.repository import InsurancePlanRepository
from app.modules.insurance_plan.schemas import (
    InsurancePlanItemUpsert,
    InsurancePlanUpsert,
)
from app.modules.product.models import Product
from app.modules.product.repository import ProductRepository

pytestmark = pytest.mark.integration


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """
    真实 PostgreSQL 事务回滚夹具：
    通过外层事务 + create_savepoint 模式，测试内任何 flush/commit 均只作用于 SAVEPOINT，
    用例结束时统一 rollback，确保真实数据库零脏数据残留。
    """
    test_engine = create_async_engine(settings.db.url, poolclass=NullPool)
    async with test_engine.connect() as conn:
        outer_tx = await conn.begin()
        session = AsyncSession(
            bind=conn,
            join_transaction_mode="create_savepoint",
            autoflush=False,
            expire_on_commit=False,
        )
        try:
            yield session
        finally:
            await session.close()
            await outer_tx.rollback()
    await test_engine.dispose()


async def test_postgres_window_function_candidates_top_n_and_premium_filter(
    db_session: AsyncSession,
) -> None:
    # 先在当前回滚事务内将已有产品临时置为 inactive，纯粹验证窗口函数在合法枚举险种下的 Top-N 与价格过滤行为
    from sqlalchemy import update

    await db_session.execute(update(Product).values(status="inactive"))

    tag = uuid4().hex[:8]
    samples = [
        Product(name=f"M1_{tag}", clause_name="C1", category="medical", insurer="保司A", min_premium=Decimal("200.00"), status="active"),
        Product(name=f"M2_{tag}", clause_name="C2", category="medical", insurer="保司A", min_premium=Decimal("350.00"), status="active"),
        Product(name=f"M3_{tag}", clause_name="C3", category="medical", insurer="保司A", min_premium=Decimal("400.00"), status="active"),
        Product(name=f"A1_{tag}", clause_name="C4", category="accident", insurer="保司B", min_premium=Decimal("150.00"), status="active"),
        Product(name=f"A2_expensive_{tag}", clause_name="C5", category="accident", insurer="保司B", min_premium=Decimal("999.00"), status="active"),
    ]
    db_session.add_all(samples)
    await db_session.flush()

    repo = ProductRepository(db_session)
    candidates = await repo.find_candidates(
        categories=["medical", "accident"],
        premium_min=Decimal("500.00"),
        limit_per_category=2,
    )

    names = [p.name for p in candidates]
    # 按 category ASC (accident -> medical), id ASC 排序；
    # accident 的 999 款被 premium_min 过滤；medical 共 3 款低于 500，窗口函数 ROW_NUMBER 只取前 2 款
    assert names == [f"A1_{tag}", f"M1_{tag}", f"M2_{tag}"]


async def test_postgres_upsert_current_plan_deletes_orphan_items(
    db_session: AsyncSession,
) -> None:
    tag = uuid4().hex[:8]
    user = User(
        username=f"it_user_{tag}",
        email=f"it_{tag}@example.com",
        password_hash="not-used",
        display_name="Integration User",
        status="active",
    )
    p1 = Product(name=f"P1_{tag}", clause_name="C1", category="medical", insurer="I1", status="active")
    p2 = Product(name=f"P2_{tag}", clause_name="C2", category="accident", insurer="I2", status="active")
    db_session.add_all([user, p1, p2])
    await db_session.flush()

    repo = InsurancePlanRepository(db_session)

    # 第一次保存 2 个方案项
    plan = await repo.upsert_current(
        user.id,
        InsurancePlanUpsert(
            plan_name="初始双险方案",
            items=[
                InsurancePlanItemUpsert(product_id=p1.id, category="medical", priority=1),
                InsurancePlanItemUpsert(product_id=p2.id, category="accident", priority=2),
            ],
        ),
    )
    count_before = await db_session.scalar(
        select(func.count()).select_from(InsurancePlanItem).where(InsurancePlanItem.plan_id == plan.id)
    )
    assert count_before == 2

    # 第二次更新只保留 1 个方案项 -> 验证 cascade="all, delete-orphan" 真正删除孤儿行
    await repo.upsert_current(
        user.id,
        InsurancePlanUpsert(
            plan_name="精简方案",
            items=[
                InsurancePlanItemUpsert(product_id=p1.id, category="medical", priority=1),
            ],
        ),
    )
    count_after = await db_session.scalar(
        select(func.count()).select_from(InsurancePlanItem).where(InsurancePlanItem.plan_id == plan.id)
    )
    assert count_after == 1


async def test_redis_sliding_window_lua_atomicity_and_blacklist_ttl() -> None:
    client = Redis.from_url(settings.redis.url, decode_responses=True)
    rl_key = f"rate_limit:pytest_it:{uuid4().hex}"
    bl_key = f"jwt:blacklist:pytest_it_{uuid4().hex}"

    try:
        r1 = await client.eval(_SLIDING_WINDOW_LUA, 1, rl_key, "1000.1", "30", "2", "m1")
        r2 = await client.eval(_SLIDING_WINDOW_LUA, 1, rl_key, "1001.2", "30", "2", "m2")
        r3 = await client.eval(_SLIDING_WINDOW_LUA, 1, rl_key, "1002.3", "30", "2", "m3")
        rl_ttl = await client.ttl(rl_key)

        assert (r1, r2, r3) == (1, 1, 0)
        assert 0 < rl_ttl <= 30

        await client.set(bl_key, "1", ex=45)
        assert await client.exists(bl_key) == 1
        assert 0 < await client.ttl(bl_key) <= 45
    finally:
        await client.delete(rl_key, bl_key)
        await client.aclose()
