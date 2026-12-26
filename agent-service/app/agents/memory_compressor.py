from collections.abc import Sequence

from langchain.chat_models import init_chat_model
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.constants import TAG_NOSTREAM

from app.agents.middleware import compact_old_tool_messages, estimate_tokens
from app.agents.schemas import InsuranceAgentState
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 每次触发压缩时，保留最近 3 轮完整对话不压缩，只把更早的对话增量压进摘要
KEEP_RECENT_TURNS = 3

SUMMARY_SYSTEM_PROMPT = """
你是保险智能顾问系统的“记忆压缩助手”。
请将【已有历史摘要】与【新增早期对话】增量合并，提炼为一份精炼、准确的结构化中文摘要（总字数不超过 500 字），严格按以下四栏输出，不要编造任何未提及的信息：

【用户画像】
年龄、性别、家庭成员、医保情况、健康状况、职业、年保费预算与保障偏好。

【已讨论产品与要点】
提及过的保险产品名称/ID、核心优缺点、用户关心的条款或顾虑。

【已保存方案与保单】
已确认保存的保险方案名称、产品清单、保单号或理赔案件号及状态。

【待跟进事项】
用户尚未决定的问题或下一步计划。

若某一栏暂无信息，写“无”。
""".strip()


def _format_messages_for_summary(messages: Sequence[BaseMessage]) -> str:
    """将待压缩的历史消息整理成紧凑可读文本，供摘要模型增量提取"""
    lines: list[str] = []
    for msg in messages:
        if isinstance(msg, HumanMessage):
            text = str(msg.content).strip()
            if text:
                lines.append(f"用户：{text}")
        elif isinstance(msg, AIMessage):
            text = str(msg.content).strip()
            if text:
                lines.append(f"顾问：{text[:800]}")
        elif isinstance(msg, ToolMessage):
            tool_name = msg.name or "tool"
            text = str(msg.content).strip()
            lines.append(f"[工具 {tool_name} 返回]：{text[:400]}")
    return "\n".join(lines)


class MemoryCompressor:
    """双水位线滚动记忆压缩器（不删除原消息，只推进 summarized_count 游标与摘要）"""

    def __init__(self, keep_recent_turns: int = KEEP_RECENT_TURNS) -> None:
        self.keep_recent_turns = keep_recent_turns
        self.model = init_chat_model(
            model=settings.llm.chat_model,
            model_provider="deepseek",
            api_key=settings.llm.api_key,
            extra_body={"thinking": {"type": "disabled"}},
        )

    async def compress(self, state: InsuranceAgentState) -> dict:
        messages = list(state.get("messages") or [])
        summarized_count = int(state.get("summarized_count") or 0)
        existing_summary = str(state.get("memory_summary") or "")

        if summarized_count >= len(messages):
            return {}

        unsummarized = messages[summarized_count:]

        # 1. 水位线检查：先按折叠旧工具后的实际开销估算，未达高水位不触发（保护 Prompt Cache）
        high_watermark = settings.llm.agent_context_max_tokens
        unsummarized_tokens = estimate_tokens(compact_old_tool_messages(unsummarized))
        if unsummarized_tokens < high_watermark:
            return {}

        # 2. 找出未压缩段中所有 HumanMessage 位置，留出最近 keep_recent_turns 轮原文
        human_indices = [
            idx for idx, msg in enumerate(unsummarized) if isinstance(msg, HumanMessage)
        ]
        if len(human_indices) <= self.keep_recent_turns:
            return {}

        cut_rel_idx = human_indices[-self.keep_recent_turns]
        if cut_rel_idx <= 0:
            return {}

        to_summarize = unsummarized[:cut_rel_idx]
        new_summarized_count = summarized_count + cut_rel_idx
        dialogue_text = _format_messages_for_summary(to_summarize)
        if not dialogue_text.strip():
            return {"summarized_count": new_summarized_count}

        # 3. 后台静默调用 LLM 生成增量摘要（带 TAG_NOSTREAM，绝不向前端 SSE 推送摘要内容！）
        user_prompt = (
            f"【已有历史摘要】\n{existing_summary or '无'}\n\n"
            f"【新增早期对话】\n{dialogue_text}"
        )
        try:
            response = await self.model.ainvoke(
                [
                    SystemMessage(content=SUMMARY_SYSTEM_PROMPT),
                    HumanMessage(content=user_prompt),
                ],
                config={"tags": [TAG_NOSTREAM]},
            )
            new_summary = str(response.content).strip()
            if not new_summary:
                return {}
        except Exception:
            logger.exception("历史对话摘要压缩失败，本次跳过压缩")
            return {}

        logger.info(
            "触发双水位线历史摘要压缩",
            old_summarized_count=summarized_count,
            new_summarized_count=new_summarized_count,
            unsummarized_tokens=unsummarized_tokens,
            summary_chars=len(new_summary),
        )
        return {
            "memory_summary": new_summary,
            "summarized_count": new_summarized_count,
        }


memory_compressor = MemoryCompressor()


async def compress_memory_node(state: InsuranceAgentState) -> dict:
    """LangGraph 节点：每轮对话结束后按高水位线静默执行增量记忆压缩"""
    return await memory_compressor.compress(state)