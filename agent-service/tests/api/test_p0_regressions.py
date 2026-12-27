from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from langgraph.types import Command
import pytest

import app.core.rate_limit as rl_mod
import app.core.security as security_mod
from app.core.security import create_access_token
from app.main import app
from app.modules.chat.router import get_chat_service
from app.modules.chat.service import ChatService
from app.modules.insurance_plan.router import get_insurance_plan_service
from app.modules.insurance_plan.service import InsurancePlanService


class _DummyBeginCtx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeEventStream:
    def __init__(self, events: list[dict], interrupt_items: list | None = None) -> None:
        self._events = events
        self._interrupts = interrupt_items or []

    def __aiter__(self):
        self._iter = iter(self._events)
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise StopAsyncIteration from exc

    async def interrupts(self):
        return self._interrupts


async def test_chat_sse_merges_multiple_additional_info_cards_without_overwrite(
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rl_mod.redis_client, "eval", AsyncMock(return_value=1))
    monkeypatch.setattr(security_mod.redis_client, "exists", AsyncMock(return_value=0))

    thread_id = uuid4()
    events = [
        {
            "method": "messages",
            "params": {"data": [{"event": "message-start", "id": "ai_msg_001"}]},
        },
        {
            "method": "custom",
            "params": {
                "data": {
                    "type": "additional_info",
                    "data": {"policies": [{"policy_no": "POL-20261227"}]},
                }
            },
        },
        {
            "method": "custom",
            "params": {
                "data": {
                    "type": "additional_info",
                    "data": {"plan_items": [{"product_id": 1, "name": "尊享e生"}]},
                }
            },
        },
        {
            "method": "custom",
            "params": {
                "data": {
                    "type": "additional_info",
                    "data": {
                        "clause_sources": [
                            {"source_id": "SRC_11111111", "clause_name": "条款A", "content": "免赔额1万"}
                        ]
                    },
                }
            },
        },
        {
            "method": "custom",
            "params": {
                "data": {
                    "type": "additional_info",
                    "data": {
                        "clause_sources": [
                            {"source_id": "SRC_11111111", "clause_name": "条款A", "content": "重复项自动去重"},
                            {"source_id": "SRC_22222222", "clause_name": "条款B", "content": "等待期30天"},
                        ]
                    },
                }
            },
        },
        {
            "method": "messages",
            "params": {"data": [{"delta": {"text": "已为您查到保单并生成方案 [SRC_11111111] [SRC_22222222]"}}]},
        },
    ]
    fake_agent = SimpleNamespace(
        astream_events=AsyncMock(
            return_value=_FakeEventStream(
                events,
                interrupt_items=[SimpleNamespace(value={"confirm_info": "确认保存？"})],
            )
        ),
        aupdate_state=AsyncMock(),
    )
    chat_service = ChatService(session=SimpleNamespace(), agent=fake_agent)
    chat_service.repository = SimpleNamespace(
        find_owned=AsyncMock(return_value=SimpleNamespace(id=thread_id, user_id=1)),
    )
    app.dependency_overrides[get_chat_service] = lambda: chat_service

    token = create_access_token(1)
    res = await api_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"thread_id": str(thread_id), "message": "帮我查保单并推荐方案"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert "event: additional_info" in res.text
    assert "event: interrupt" in res.text
    assert "event: done" in res.text

    # P0 回归核心断言：多次推送的 policies、plan_items 以及多产品对比时的多批 clause_sources 必须全部合并去重保存
    fake_agent.aupdate_state.assert_awaited_once()
    _, state_payload = fake_agent.aupdate_state.await_args.args
    merged = state_payload["additional_info"]["ai_msg_001"]
    assert "policies" in merged and "plan_items" in merged
    assert [s["source_id"] for s in merged["clause_sources"]] == ["SRC_11111111", "SRC_22222222"]


async def test_chat_resume_uses_command_and_blocks_idor_thread_with_404(
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rl_mod.redis_client, "eval", AsyncMock(return_value=1))
    monkeypatch.setattr(security_mod.redis_client, "exists", AsyncMock(return_value=0))

    thread_id = uuid4()
    fake_agent = SimpleNamespace(
        astream_events=AsyncMock(return_value=_FakeEventStream([])),
        aupdate_state=AsyncMock(),
    )
    chat_service = ChatService(session=SimpleNamespace(), agent=fake_agent)

    # 1. 非本人会话 -> 必须返回 404，且绝不触发 Agent 执行（防 IDOR 越权）
    chat_service.repository = SimpleNamespace(find_owned=AsyncMock(return_value=None))
    app.dependency_overrides[get_chat_service] = lambda: chat_service

    token = create_access_token(2)
    idor_res = await api_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"thread_id": str(thread_id), "message": "偷看别人会话"},
    )
    assert idor_res.status_code == 404
    fake_agent.astream_events.assert_not_awaited()

    # 2. 本人恢复审批 -> 必须向 LangGraph 传入 Command(resume=decision)
    chat_service.repository = SimpleNamespace(
        find_owned=AsyncMock(return_value=SimpleNamespace(id=thread_id, user_id=2))
    )
    resume_res = await api_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"thread_id": str(thread_id), "decision": {"action": "approve"}},
    )
    assert resume_res.status_code == 200
    first_arg = fake_agent.astream_events.await_args.args[0]
    assert isinstance(first_arg, Command)
    assert first_arg.resume == {"action": "approve"}


async def test_mark_item_insured_row_lock_state_machine_idempotency_and_anti_idor(
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_mod.redis_client, "exists", AsyncMock(return_value=0))

    plan_id = uuid4()
    item1_id = uuid4()
    item2_id = uuid4()
    now = datetime.now(timezone.utc)

    prod1 = SimpleNamespace(
        id=1,
        name="尊享e生2025",
        category="medical",
        clause_name="众安个人住院医疗条款",
        insurer="众安保险",
        min_premium=Decimal("300.00"),
    )
    prod2 = SimpleNamespace(
        id=2,
        name="达尔文12号",
        category="critical_illness",
        clause_name="重大疾病保险条款",
        insurer="复星联合健康",
        min_premium=Decimal("3200.00"),
    )

    item1 = SimpleNamespace(
        id=item1_id,
        plan_id=plan_id,
        product_id=1,
        category="medical",
        priority=1,
        recommendation_reason="医疗险",
        annual_premium_budget=Decimal("350.00"),
        status="uninsured",
        product=prod1,
    )
    item2 = SimpleNamespace(
        id=item2_id,
        plan_id=plan_id,
        product_id=2,
        category="critical_illness",
        priority=2,
        recommendation_reason="重疾险",
        annual_premium_budget=Decimal("3200.00"),
        status="uninsured",
        product=prod2,
    )
    plan = SimpleNamespace(
        id=plan_id,
        user_id=10,
        plan_name="成人双险方案",
        summary="全面保障",
        budget_note=None,
        insured_profile={"name": "张三"},
        status="uninsured",
        annual_premium_budget=Decimal("3550.00"),
        version=1,
        created_at=now,
        updated_at=now,
        items=[item1, item2],
    )

    lock_flags: list[bool] = []
    created_policies: list = []

    async def _find_owned(pid, uid, *, for_update: bool = False):
        lock_flags.append(for_update)
        if pid == plan_id and uid == 10:
            return plan
        return None

    async def _add_policy(policy):
        created_policies.append(policy)
        return policy

    active_policy_ids: set[int] = set()

    async def _find_active_policy_product_ids(uid, product_ids):
        return {pid for pid in product_ids if pid in active_policy_ids}

    plan_service = InsurancePlanService(
        session=SimpleNamespace(begin=_DummyBeginCtx, begin_nested=_DummyBeginCtx)
    )
    plan_service.repository = SimpleNamespace(
        find_owned=_find_owned,
        add_policy=_add_policy,
        find_active_policy_product_ids=_find_active_policy_product_ids,
    )
    app.dependency_overrides[get_insurance_plan_service] = lambda: plan_service

    owner_token = create_access_token(10)
    attacker_token = create_access_token(99)

    # 1. 非本人请求 -> 404 防越权
    idor_res = await api_client.patch(
        f"/api/v1/insurance-plans/{plan_id}/items/{item1_id}/insured",
        headers={"Authorization": f"Bearer {attacker_token}"},
    )
    assert idor_res.status_code == 404
    assert len(created_policies) == 0

    # 2. 投保第 1 项 -> 必须传 for_update=True，方案状态推进为 applying，生成 1 张保单
    res1 = await api_client.patch(
        f"/api/v1/insurance-plans/{plan_id}/items/{item1_id}/insured",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert res1.status_code == 200
    assert res1.json()["status"] == "applying"
    assert True in lock_flags
    assert len(created_policies) == 1

    # 3. 重复点击投保第 1 项 -> 幂等保护，绝不重复生成第 2 张保单
    res_dup = await api_client.patch(
        f"/api/v1/insurance-plans/{plan_id}/items/{item1_id}/insured",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert res_dup.status_code == 200
    assert res_dup.json()["status"] == "applying"
    assert len(created_policies) == 1

    # 4. 模拟用户已通过其他方案持有产品 2 的生效保单 -> 仅同步状态为 insured，绝不重复出单
    active_policy_ids.add(2)
    res2 = await api_client.patch(
        f"/api/v1/insurance-plans/{plan_id}/items/{item2_id}/insured",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert res2.status_code == 200
    assert res2.json()["status"] == "insured"
    assert len(created_policies) == 1
