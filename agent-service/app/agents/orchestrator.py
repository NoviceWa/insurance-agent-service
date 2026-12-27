from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.agents.chitchat import init_chitchat_agent
from app.agents.claim_assistant import init_claim_agent
from app.agents.insurance_advisor import init_insurance_agent
from app.agents.memory_compressor import compress_memory_node
from app.agents.schemas import InsuranceAgentContext, InsuranceAgentState, Intent
from app.core.logging import get_logger
from .intent_router import intent_router

logger = get_logger(__name__)

# 连续触发 fallback 达到该次数时，自动升级转人工客服
MAX_FALLBACK_COUNT = 2


# 一、定义节点

# 1. 路由节点
async def route_node(
    state: InsuranceAgentState,
) -> Command[Intent]:
    """意图识别与兜底升级路由节点"""
    # 1. 获取 active_workflow，即上一轮会话的工作流
    previous_workflow = state.get("active_workflow", "")
    # 2. 获取上轮 AI 消息
    previous_ai_message = find_previous_ai_message(state["messages"])
    # 3. 拼接上下文
    context = f"上轮对话工作流:{previous_workflow}\n上轮对话AI回复:{previous_ai_message}"
    # 4. 意图识别
    user_message = str(state["messages"][-1].content)
    result = await intent_router.route(user_message, context)

    # 4.1 返回 str，说明是规则命中的简单寒暄，清零 fallback 计数并直接结束
    if isinstance(result, str):
        return Command(
            update={
                "messages": [AIMessage(content=result)],
                "previous_workflow": previous_workflow,
                "active_workflow": "chitchat",
                "fallback_count": 0,
                "fallback_reason": "",
                "clarify_question": "",
            },
            goto=END,
        )

    # 4.2 命中 fallback：累加计数，连续达到阈值时自动升级转人工
    if result.intent == "fallback":
        next_fallback_count = int(state.get("fallback_count") or 0) + 1
        if next_fallback_count >= MAX_FALLBACK_COUNT:
            logger.warning(
                "连续触发fallback达到上限，自动升级转人工",
                fallback_count=next_fallback_count,
                reason=result.reason,
            )
            return Command(
                update={
                    "previous_workflow": previous_workflow,
                    "active_workflow": "human_handoff",
                    "fallback_count": next_fallback_count,
                    "fallback_reason": f"连续 {next_fallback_count} 次未能明确意图（{result.reason}）",
                    "clarify_question": "",
                },
                goto="human_handoff",
            )

        return Command(
            update={
                "previous_workflow": previous_workflow,
                "active_workflow": "fallback",
                "fallback_count": next_fallback_count,
                "fallback_reason": result.reason,
                "clarify_question": result.clarify_question or "",
            },
            goto="fallback",
        )

    # 4.3 命中正常业务意图：清零 fallback 计数并路由到对应子 Agent
    return Command(
        update={
            "previous_workflow": previous_workflow,
            "active_workflow": result.intent,
            "fallback_count": 0,
            "fallback_reason": "",
            "clarify_question": "",
        },
        goto=result.intent,
    )


def find_previous_ai_message(messages: list[BaseMessage]) -> str:
    """查找本轮用户消息之前最近一条可展示的AI回复"""

    for message in reversed(messages[:-1]):
        if not isinstance(message, AIMessage):
            continue
        if message.tool_calls:
            continue
        if message.text:
            return message.text
    return ""


# 5. 人工节点
def human_handoff_node(state: InsuranceAgentState) -> dict:
    fallback_count = int(state.get("fallback_count") or 0)
    if fallback_count >= MAX_FALLBACK_COUNT:
        reply = (
            "抱歉连续几次没能准确理解您的需求，已为您自动升级并记录转人工请求，"
            "人工客服将尽快联系您协助处理。您也可以补充具体问题继续咨询。"
        )
    else:
        reply = (
            "已为您记录转人工请求，人工客服将尽快接入为您处理。"
            "等待期间如有保单号或具体诉求，也可以先发给我为您备注。"
        )

    return {
        "messages": [AIMessage(reply)],
        "fallback_count": 0,
        "fallback_reason": "",
    }


# 6. fallback 节点（动态上下文澄清）
def fallback_node(state: InsuranceAgentState) -> dict:
    clarify_question = str(state.get("clarify_question") or "").strip()
    previous_workflow = state.get("previous_workflow", "")

    if clarify_question:
        reply = f"{clarify_question}\n（您也可以直接回复「转人工」联系人工客服。）"
    elif previous_workflow == "recommendation_plan":
        reply = (
            "抱歉，我没太明白您刚才的意思。请问您是想继续调整当前的保险方案、"
            "了解某款产品的条款细节，还是切换咨询理赔事宜呢？\n"
            "如需人工协助，也可以直接回复「转人工」。"
        )
    elif previous_workflow == "claim":
        reply = (
            "抱歉，我没太明白您刚才的意思。请问您是想查询名下保单、"
            "跟进理赔进度，还是获取理赔材料与指引呢？\n"
            "如需人工协助，也可以直接回复「转人工」。"
        )
    else:
        reply = (
            "抱歉，我还不太确定您的需求。您可以直接告诉我以下任意一项：\n"
            "1. 咨询保险产品、条款或保费试算\n"
            "2. 定制个人/家庭保险推荐方案\n"
            "3. 查询我的保单、理赔进度或理赔指引\n"
            "如需人工协助，也可以直接回复「转人工」。"
        )

    return {"messages": [AIMessage(reply)]}


# 二、定义主Graph
def init_insurance_orchestrator(
    checkpointer: AsyncPostgresSaver,
):
    """初始化保险顾问主Graph"""

    builder = StateGraph(InsuranceAgentState, context_schema=InsuranceAgentContext)
    builder.add_node("route", route_node)
    builder.add_node("chitchat", init_chitchat_agent())
    builder.add_node("recommendation_plan", init_insurance_agent())
    builder.add_node("claim", init_claim_agent())
    builder.add_node("human_handoff", human_handoff_node)
    builder.add_node("fallback", fallback_node)
    builder.add_node("compress_memory", compress_memory_node)

    builder.add_edge(START, "route")
    builder.add_edge("chitchat", "compress_memory")
    builder.add_edge("recommendation_plan", "compress_memory")
    builder.add_edge("claim", "compress_memory")
    builder.add_edge("compress_memory", END)
    builder.add_edge("human_handoff", END)
    builder.add_edge("fallback", END)

    return builder.compile(checkpointer=checkpointer)