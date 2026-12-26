from collections.abc import Sequence
import json

from langchain.agents.middleware import ModelRequest, wrap_model_call
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    trim_messages,
)

from app.core.logging import get_logger

logger = get_logger(__name__)


def _message_text(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return json.dumps(content, ensure_ascii=False, default=str)


def estimate_tokens(messages: Sequence[BaseMessage] | BaseMessage) -> int:
    """中英文混合 Token 估算器（中文按 ~0.7 token/字，ASCII 按 ~0.25 token/字）"""
    msg_list = [messages] if isinstance(messages, BaseMessage) else list(messages)
    total = 0.0
    for msg in msg_list:
        text = _message_text(msg)
        if isinstance(msg, AIMessage) and msg.tool_calls:
            text += json.dumps(msg.tool_calls, ensure_ascii=False, default=str)
        ascii_chars = sum(1 for ch in text if ord(ch) < 128)
        non_ascii_chars = len(text) - ascii_chars
        total += ascii_chars * 0.25 + non_ascii_chars * 0.7 + 4
    return int(total)


def compact_old_tool_messages(
    messages: Sequence[BaseMessage],
    max_chars: int = 300,
) -> list[BaseMessage]:
    """
    折叠历史轮次的超大 ToolMessage（仅构造副本，绝不修改 Checkpointer 原对象）：
    - 当前轮次（最后一条 HumanMessage 之后）的工具结果 100% 完整保留；
    - 之前轮次超过 max_chars 的 ToolMessage 折叠为 1 行占位，同时保留 tool_call_id 合法配对。
    """
    msg_list = list(messages)
    last_human_idx = -1
    for idx in range(len(msg_list) - 1, -1, -1):
        if isinstance(msg_list[idx], HumanMessage):
            last_human_idx = idx
            break

    if last_human_idx <= 0:
        return msg_list

    compacted: list[BaseMessage] = []
    for idx, msg in enumerate(msg_list):
        if idx < last_human_idx and isinstance(msg, ToolMessage):
            text = _message_text(msg)
            if len(text) > max_chars:
                tool_name = msg.name or "tool"
                placeholder = (
                    f"[历史工具结果已折叠: {tool_name}，原长 {len(text)} 字符；"
                    f"关键结论已体现在后续回复中，如需原文可重新调用工具]"
                )
                compacted.append(msg.model_copy(update={"content": placeholder}))
                continue
        compacted.append(msg)
    return compacted


def trim_conversation_messages(
    messages: Sequence[BaseMessage],
    max_tokens: int = 12000,
) -> list[BaseMessage]:
    """硬上限裁剪：保留最新完整轮次，绝不拆散 tool_calls / ToolMessage 配对"""
    msg_list = list(messages)
    if not msg_list:
        return []

    trimmed = trim_messages(
        msg_list,
        max_tokens=max_tokens,
        token_counter=estimate_tokens,
        strategy="last",
        start_on="human",
        include_system=True,
    )
    if trimmed:
        return trimmed

    # 极端兜底：单轮本身超限时，至少完整保留最后一条 HumanMessage 起的当前轮次
    for idx in range(len(msg_list) - 1, -1, -1):
        if isinstance(msg_list[idx], HumanMessage):
            return msg_list[idx:]
    return msg_list[-1:]


def prepare_context_messages(
    messages: Sequence[BaseMessage],
    *,
    max_tokens: int = 12000,
    summarized_count: int = 0,
    compact_tool_chars: int = 300,
) -> list[BaseMessage]:
    """三步组装发给 LLM 的近期消息：游标切片 -> 旧工具折叠 -> Token 硬上限裁剪"""
    msg_list = list(messages)
    if not msg_list:
        return []

    # 1. 按已摘要游标切出未压缩的尾部消息（并确保从完整 HumanMessage 开始）
    if 0 < summarized_count < len(msg_list):
        tail = msg_list[summarized_count:]
        first_human = next(
            (i for i, m in enumerate(tail) if isinstance(m, HumanMessage)),
            None,
        )
        msg_list = tail[first_human:] if first_human is not None else msg_list

    # 2. 折叠历史轮次的超大 ToolMessage
    compacted = compact_old_tool_messages(msg_list, max_chars=compact_tool_chars)

    # 3. 最终 Token 硬上限兜底裁剪
    return trim_conversation_messages(compacted, max_tokens=max_tokens)


def build_system_with_memory(
    base_system: SystemMessage | str | None,
    memory_summary: str | None,
) -> SystemMessage | None:
    """将历史滚动摘要拼接到系统提示词末尾（无摘要时原样返回，保护 Prompt Cache 前缀）"""
    summary = (memory_summary or "").strip()
    if not summary:
        if isinstance(base_system, str):
            return SystemMessage(content=base_system)
        return base_system

    base_text = (
        base_system
        if isinstance(base_system, str)
        else (_message_text(base_system) if base_system is not None else "")
    )
    merged = (
        f"{base_text}\n\n"
        f"【历史对话摘要与用户画像（供参考，若与最新对话冲突请以最新对话为准）】\n"
        f"{summary}"
    ).strip()
    return SystemMessage(content=merged)


def build_trim_middleware(
    max_tokens: int = 12000,
    compact_tool_chars: int = 300,
):
    """构建企业级上下文组装中间件（只影响本次模型调用，绝不改动 Checkpointer 历史）"""

    @wrap_model_call
    async def trim_context(request: ModelRequest, handler):
        state = request.state or {}
        memory_summary = str(state.get("memory_summary") or "")
        summarized_count = int(state.get("summarized_count") or 0)

        before_tokens = estimate_tokens(request.messages)
        prepared = prepare_context_messages(
            request.messages,
            max_tokens=max_tokens,
            summarized_count=summarized_count,
            compact_tool_chars=compact_tool_chars,
        )
        after_tokens = estimate_tokens(prepared)

        if after_tokens < before_tokens or summarized_count > 0:
            logger.info(
                "上下文压缩组装完成",
                before_messages=len(request.messages),
                after_messages=len(prepared),
                before_tokens=before_tokens,
                after_tokens=after_tokens,
                summarized_count=summarized_count,
            )

        next_system = build_system_with_memory(
            request.system_message,
            memory_summary,
        )
        return await handler(
            request.override(
                messages=prepared,
                system_message=next_system,
            )
        )

    return trim_context