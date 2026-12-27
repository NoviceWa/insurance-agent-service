from unittest.mock import AsyncMock

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.constants import TAG_NOSTREAM
import pytest

from app.agents.memory_compressor import MemoryCompressor
from app.agents.middleware import (
    build_system_with_memory,
    compact_old_tool_messages,
    estimate_tokens,
    prepare_context_messages,
)
import app.agents.memory_compressor as mc_mod


def test_estimate_tokens_weights_cjk_above_ascii_and_counts_tool_calls() -> None:
    zh_tokens = estimate_tokens(HumanMessage(content="保" * 1000))
    en_tokens = estimate_tokens(HumanMessage(content="a" * 1000))
    assert zh_tokens > en_tokens * 2

    ai_plain = AIMessage(content="正在查询")
    ai_with_tool = AIMessage(
        content="正在查询",
        tool_calls=[{"id": "call_1", "name": "search_products", "args": {"keyword": "达尔文12号"}}],
    )
    assert estimate_tokens(ai_with_tool) > estimate_tokens(ai_plain)


def test_compact_old_tool_messages_folds_history_keeps_current_turn_and_is_immutable() -> None:
    old_long_text = "历史条款内容" * 120
    curr_long_text = "本轮最新条款" * 120
    old_tool = ToolMessage(content=old_long_text, tool_call_id="call_old", name="query_product_clause")
    curr_tool = ToolMessage(content=curr_long_text, tool_call_id="call_now", name="query_product_clause")

    msgs = [
        HumanMessage(content="第一轮提问"),
        AIMessage(content="", tool_calls=[{"id": "call_old", "name": "query_product_clause", "args": {}}]),
        old_tool,
        AIMessage(content="第一轮回答"),
        HumanMessage(content="第二轮提问"),
        AIMessage(content="", tool_calls=[{"id": "call_now", "name": "query_product_clause", "args": {}}]),
        curr_tool,
    ]

    compacted = compact_old_tool_messages(msgs, max_chars=300)

    # 历史长 ToolMessage 被折叠，但保留原 tool_call_id 与 name，且绝不污染原对象
    assert "历史工具结果已折叠" in compacted[2].content
    assert compacted[2].tool_call_id == "call_old"
    assert compacted[2].name == "query_product_clause"
    assert old_tool.content == old_long_text

    # 当前轮次长 ToolMessage 100% 完整保留
    assert compacted[6].content == curr_long_text


def test_prepare_context_messages_slices_by_cursor_and_never_orphans_tool_pair() -> None:
    msgs = [
        HumanMessage(content="早期对话1"),
        AIMessage(content="早期回复1"),
        ToolMessage(content="孤立残余工具消息", tool_call_id="orphan"),
        HumanMessage(content="保留对话" + "甲" * 200),
        AIMessage(content="", tool_calls=[{"id": "c2", "name": "search_products", "args": {}}]),
        ToolMessage(content="产品结果", tool_call_id="c2"),
        AIMessage(content="推荐如下"),
        HumanMessage(content="最新一轮问题"),
    ]
    # 游标切在孤立 ToolMessage 处，必须自动对齐到下一条 HumanMessage
    prepared = prepare_context_messages(msgs, max_tokens=80, summarized_count=2)
    assert isinstance(prepared[0], HumanMessage)
    assert prepared[-1].content == "最新一轮问题"


def test_build_system_with_memory_protects_prompt_cache_when_empty() -> None:
    base = SystemMessage(content="你是智能保险顾问")
    assert build_system_with_memory(base, None) is base
    assert build_system_with_memory(base, "   ") is base

    merged = build_system_with_memory(base, "30岁男性，预算5000")
    assert merged is not None
    assert merged.content.startswith("你是智能保险顾问")
    assert "30岁男性，预算5000" in merged.content


async def test_memory_compressor_dual_watermark_and_nostream_tag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compressor = MemoryCompressor(keep_recent_turns=3)
    mock_ainvoke = AsyncMock(return_value=AIMessage(content="【用户画像】30岁已婚"))
    compressor.model = AsyncMock()
    compressor.model.ainvoke = mock_ainvoke

    # 构造 5 轮对话
    messages = []
    for i in range(5):
        messages.append(HumanMessage(content=f"第{i}轮提问：" + "保险咨询" * 40))
        messages.append(AIMessage(content=f"第{i}轮回答：" + "保障方案" * 40))

    # 1. 高水位很大时：不触发 LLM 调用（保护 Prompt Cache）
    monkeypatch.setattr(mc_mod.settings.llm, "agent_context_max_tokens", 99999)
    res_skip = await compressor.compress({"messages": messages, "summarized_count": 0})
    assert res_skip == {}
    mock_ainvoke.assert_not_awaited()

    # 2. 达到高水位时：保留最近 3 轮（即只压缩前 2 轮 = 前 4 条消息），且必须携带 TAG_NOSTREAM
    monkeypatch.setattr(mc_mod.settings.llm, "agent_context_max_tokens", 200)
    res_done = await compressor.compress({"messages": messages, "summarized_count": 0})
    assert res_done == {
        "memory_summary": "【用户画像】30岁已婚",
        "summarized_count": 4,
    }
    _, kwargs = mock_ainvoke.await_args
    assert kwargs["config"] == {"tags": [TAG_NOSTREAM]}

    # 3. 摘要模型异常时：静默返回 {}，不中断主流程
    compressor.model.ainvoke = AsyncMock(side_effect=RuntimeError("LLM timeout"))
    res_err = await compressor.compress({"messages": messages, "summarized_count": 0})
    assert res_err == {}
