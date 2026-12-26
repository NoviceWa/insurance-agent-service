from collections.abc import Sequence

from langchain.agents.middleware import ModelRequest, wrap_model_call
from langchain_core.messages import BaseMessage, HumanMessage, trim_messages

from app.core.logging import get_logger

logger = get_logger(__name__)


def trim_conversation_messages(
    messages: Sequence[BaseMessage],
    max_tokens: int = 8000,
) -> list[BaseMessage]:
    """裁剪发给大模型的历史消息：保留最新完整轮次，绝不拆散 tool_calls / ToolMessage 配对"""
    msg_list = list(messages)
    if not msg_list:
        return []

    trimmed = trim_messages(
        msg_list,
        max_tokens=max_tokens,
        token_counter="approximate",
        strategy="last",
        start_on="human",
        include_system=True,
    )
    if trimmed:
        return trimmed

    # 极端兜底：如果单轮消息（例如刚检索出超大条款）本身就超过了 max_tokens，
    # 至少完整保留最后一条 HumanMessage 起的当前轮次，避免发空列表或孤立 ToolMessage 报错
    for idx in range(len(msg_list) - 1, -1, -1):
        if isinstance(msg_list[idx], HumanMessage):
            return msg_list[idx:]
    return msg_list[-1:]


def build_trim_middleware(max_tokens: int = 8000):
    """构建模型调用前上下文裁剪中间件（只改本次请求，不动 Checkpointer 原始历史）"""

    @wrap_model_call
    async def trim_context(request: ModelRequest, handler):
        original_count = len(request.messages)
        trimmed = trim_conversation_messages(request.messages, max_tokens=max_tokens)
        if len(trimmed) < original_count:
            logger.info(
                "触发对话上下文裁剪",
                before_messages=original_count,
                after_messages=len(trimmed),
                max_tokens=max_tokens,
            )
        return await handler(request.override(messages=trimmed))

    return trim_context