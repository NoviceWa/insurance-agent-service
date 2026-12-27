from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from langchain_core.messages import HumanMessage
from langgraph.errors import GraphInterrupt
import pytest

import app.agents.intent_router as ir
import app.agents.orchestrator as orch
from app.agents.schemas import InsuranceAgentContext, RouteResult
from app.agents import tools as tools_mod
from app.modules.insurance_plan.schemas import (
    InsurancePlanCreate,
    InsurancePlanItemCreate,
)
from app.modules.policy.exceptions import PolicyNotFoundError
from app.modules.product.exceptions import ProductNotFoundError


class _OkSessionCtx:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _BrokenSessionCtx:
    async def __aenter__(self):
        raise RuntimeError("PostgreSQL connection refused")

    async def __aexit__(self, exc_type, exc, tb):
        return False


def test_keyword_fallback_priority_human_handoff_beats_claim() -> None:
    res = ir.match_keyword_fallback("我要投诉你们理赔太慢，找人工！")
    assert res is not None and res.intent == "human_handoff"

    res_claim = ir.match_keyword_fallback("查询我的保单和理赔进度")
    assert res_claim is not None and res_claim.intent == "claim"

    res_rec = ir.match_keyword_fallback("百万医疗险免赔额是多少")
    assert res_rec is not None and res_rec.intent == "recommendation_plan"


async def test_intent_router_low_confidence_gate_and_llm_outage_rescue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 低置信度 (< 0.6) 主动降级 fallback 并保留澄清问题
    monkeypatch.setattr(
        ir.intent_router,
        "model",
        SimpleNamespace(
            ainvoke=AsyncMock(
                return_value=RouteResult(
                    intent="claim",
                    reason="猜测",
                    confidence=0.42,
                    clarify_question="请问您是想查重疾险条款还是办理理赔？",
                )
            )
        ),
    )
    low = await ir.intent_router.route("这个怎么弄", "")
    assert isinstance(low, RouteResult)
    assert low.intent == "fallback"
    assert "重疾险条款" in (low.clarify_question or "")

    # LLM 抛异常时先走关键词救场，救不回再进 fallback
    monkeypatch.setattr(
        ir.intent_router,
        "model",
        SimpleNamespace(ainvoke=AsyncMock(side_effect=RuntimeError("503"))),
    )
    rescued = await ir.intent_router.route("帮我查一下保单", "")
    assert isinstance(rescued, RouteResult) and rescued.intent == "claim"

    unmatched = await ir.intent_router.route("？？？", "")
    assert isinstance(unmatched, RouteResult) and unmatched.intent == "fallback"


async def test_orchestrator_fallback_clarification_and_auto_escalation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        orch.intent_router,
        "route",
        AsyncMock(
            return_value=RouteResult(
                intent="fallback",
                reason="模糊输入",
                confidence=0.2,
                clarify_question="您是想继续调整方案还是咨询理赔？",
            )
        ),
    )

    # 第 1 次 fallback -> 进入 fallback_node 动态澄清
    cmd1 = await orch.route_node(
        {
            "messages": [HumanMessage(content="？")],
            "active_workflow": "recommendation_plan",
            "fallback_count": 0,
        }
    )
    assert cmd1.goto == "fallback"
    assert cmd1.update["fallback_count"] == 1
    fb_reply = orch.fallback_node(
        {
            "messages": [],
            "previous_workflow": cmd1.update["previous_workflow"],
            "clarify_question": cmd1.update["clarify_question"],
        }
    )
    assert "继续调整方案" in fb_reply["messages"][0].content

    # 第 2 次连续 fallback -> 自动升级转人工，并由 human_handoff_node 归零计数
    cmd2 = await orch.route_node(
        {
            "messages": [HumanMessage(content="？？")],
            "active_workflow": "fallback",
            "fallback_count": 1,
        }
    )
    assert cmd2.goto == "human_handoff"
    assert cmd2.update["fallback_count"] == 2
    hh_out = orch.human_handoff_node({"messages": [], "fallback_count": 2})
    assert "自动升级" in hh_out["messages"][0].content
    assert hh_out["fallback_count"] == 0

    # 命中正常业务意图时清零 fallback_count
    monkeypatch.setattr(
        orch.intent_router,
        "route",
        AsyncMock(return_value=RouteResult(intent="claim", reason="明确查理赔", confidence=0.95)),
    )
    cmd_ok = await orch.route_node(
        {
            "messages": [HumanMessage(content="查理赔")],
            "active_workflow": "fallback",
            "fallback_count": 1,
        }
    )
    assert cmd_ok.goto == "claim"
    assert cmd_ok.update["fallback_count"] == 0


async def test_query_product_clause_degrades_to_db_on_rag_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    fake_rag = types.ModuleType("app.rag")
    fake_rag.retriever = SimpleNamespace(
        retrieve=AsyncMock(side_effect=RuntimeError("Milvus unavailable"))
    )
    monkeypatch.setitem(sys.modules, "app.rag", fake_rag)

    fake_product = SimpleNamespace(
        name="尊享e生2025",
        clause_name="众安个人住院医疗保险条款",
        insurer="众安保险",
        target_group="0-70周岁",
        highlights=["百万医疗", "外购药报销"],
        description="热门百万医疗险",
    )

    class _FakeProductService:
        def __init__(self, _session):
            pass

        async def get_product(self, product_id: int):
            if product_id == 404:
                raise ProductNotFoundError
            return fake_product

    monkeypatch.setattr(tools_mod, "AsyncSessionFactory", lambda: _OkSessionCtx())
    monkeypatch.setattr(tools_mod, "ProductService", _FakeProductService)
    runtime = SimpleNamespace(
        context=InsuranceAgentContext(user_id=1),
        stream_writer=MagicMock(),
    )

    degraded = await tools_mod.query_product_clause.coroutine(
        query="等待期", product_id=1, runtime=runtime
    )
    assert "系统降级提示" in degraded and "尊享e生2025" in degraded

    missing = await tools_mod.query_product_clause.coroutine(
        query="等待期", product_id=404, runtime=runtime
    )
    assert "product_id=404" in missing and "search_products" in missing

    monkeypatch.setattr(tools_mod, "AsyncSessionFactory", lambda: _BrokenSessionCtx())
    both_down = await tools_mod.query_product_clause.coroutine(
        query="等待期", product_id=1, runtime=runtime
    )
    assert "均暂时不可用" in both_down


async def test_query_product_clause_pushes_clause_sources_and_formats_source_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    chunk_uuid = uuid4()
    fake_chunk = SimpleNamespace(
        id=chunk_uuid,
        product_id=1,
        clause_name="众安个人住院医疗保险条款",
        section_path=["第二章 保险责任", "第一节 一般医疗保险金"],
        content="一般医疗保险金年免赔额为1万元。",
    )
    fake_rag = types.ModuleType("app.rag")
    fake_rag.retriever = SimpleNamespace(retrieve=AsyncMock(return_value=[fake_chunk]))
    monkeypatch.setitem(sys.modules, "app.rag", fake_rag)

    writer = MagicMock()
    runtime = SimpleNamespace(
        context=InsuranceAgentContext(user_id=1),
        stream_writer=writer,
    )

    output = await tools_mod.query_product_clause.coroutine(
        query="免赔额是多少", product_id=1, runtime=runtime
    )
    expected_source_id = f"SRC_{str(chunk_uuid).replace('-', '')[:8]}"
    assert f"来源编号：{expected_source_id}" in output
    assert "一般医疗保险金年免赔额为1万元" in output

    writer.assert_called_once()
    pushed = writer.call_args.args[0]
    assert pushed["type"] == "additional_info"
    sources = pushed["data"]["clause_sources"]
    assert len(sources) == 1
    assert sources[0]["source_id"] == expected_source_id
    assert sources[0]["clause_name"] == "众安个人住院医疗保险条款"
    assert sources[0]["section_path"] == ["第二章 保险责任", "第一节 一般医疗保险金"]


async def test_claim_tools_handle_invalid_uuid_and_missing_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = SimpleNamespace(
        context=InsuranceAgentContext(user_id=1),
        stream_writer=MagicMock(),
    )

    bad_claim = await tools_mod.query_user_claims.coroutine(
        runtime=runtime, policy_id="invalid-uuid"
    )
    assert isinstance(bad_claim, dict) and "不是合法的 UUID" in bad_claim["error"]

    class _FakeClaimService:
        def __init__(self, _session):
            pass

        async def get_claim_guide(self, user_id: int, policy_id):
            raise PolicyNotFoundError

    monkeypatch.setattr(tools_mod, "AsyncSessionFactory", lambda: _OkSessionCtx())
    monkeypatch.setattr(tools_mod, "ClaimService", _FakeClaimService)

    not_owned = await tools_mod.get_policy_claim_guide.coroutine(
        policy_id=str(uuid4()),
        runtime=runtime,
    )
    assert "未找到属于当前用户的保单" in not_owned["error"]


async def test_save_insurance_plan_propagates_interrupt_and_reports_db_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = SimpleNamespace(
        context=InsuranceAgentContext(user_id=1),
        stream_writer=MagicMock(),
    )
    plan = InsurancePlanCreate(
        plan_name="家庭保障方案",
        items=[
            InsurancePlanItemCreate(
                product_id=1,
                product_name="尊享e生2025",
                category="medical",
                recommendation_reason="核心医疗保障",
            )
        ],
    )

    # 1. GraphInterrupt 绝不能被 except Exception 吞掉
    def _raise_graph_interrupt(payload):
        raise GraphInterrupt(payload)

    monkeypatch.setattr(tools_mod, "interrupt", _raise_graph_interrupt)
    with pytest.raises(GraphInterrupt):
        await tools_mod.save_insurance_plan.coroutine(plan=plan, runtime=runtime)

    # 2. 用户批准后 DB 故障 -> 必须返回 saved=False，严禁伪造成功
    monkeypatch.setattr(tools_mod, "interrupt", lambda payload: {"action": "approve"})
    monkeypatch.setattr(tools_mod, "AsyncSessionFactory", lambda: _BrokenSessionCtx())
    failed = await tools_mod.save_insurance_plan.coroutine(plan=plan, runtime=runtime)
    assert failed["saved"] is False
    assert "error" in failed
