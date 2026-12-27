import re
from typing import Literal

from langchain.chat_models import init_chat_model
from langchain.messages import HumanMessage, SystemMessage

from app.agents.schemas import Intent, RouteResult
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 低于该置信度时，不盲目路由到业务子Agent，主动降级进入 fallback 澄清
CONFIDENCE_THRESHOLD = 0.6

SYSTEM_PROMPT = """
你是保险商城智能客服的意图识别节点，请结合历史对话与用户本轮消息，判断应该交给哪个工作流。

intent 只能从以下选项中选择：
- recommendation_plan：保险产品咨询、产品条款、保费试算、保险推荐、方案管理和投保咨询
- claim：报案、理赔责任、理赔材料、理赔流程、理赔进度和我的保单查询
- human_handoff：投诉、高风险问题或用户明确要求人工服务
- chitchat：与保险业务无关的普通聊天
- fallback：信息过于模糊或无法判断用户意图

评分与澄清要求：
1. confidence（0.0 ~ 1.0）：
   - 意图非常明确：0.8 ~ 1.0
   - 依赖上下文推测、表述较模糊或有歧义：0.4 ~ 0.7
   - 完全无法判断（如仅发了“？”、“这个”、“123”且上下文无法推断）：0.0 ~ 0.4
2. clarify_question：
   - 当 intent 为 fallback 或 confidence < 0.6 时，结合历史对话给出一句简短、礼貌的澄清问题，帮助用户明确需求；
   - 意图明确（confidence >= 0.6 且非 fallback）时填 null。
""".strip()

# LLM 路由异常时的关键词兜底规则（按优先级从高到低匹配：高风险转人工 > 理赔 > 产品推荐）
KEYWORD_FALLBACK_RULES: tuple[tuple[Intent, tuple[str, ...]], ...] = (
    (
        "human_handoff",
        ("转人工", "人工客服", "找人工", "要人工", "投诉", "举报", "维权", "银保监"),
    ),
    (
        "claim",
        ("理赔", "报案", "出险", "赔付", "申请表", "我的保单", "查保单", "保单"),
    ),
    (
        "recommendation_plan",
        ("重疾", "医疗险", "意外险", "寿险", "百万医疗", "保险方案", "推荐", "保费", "试算", "条款", "投保", "免赔额", "等待期", "产品"),
    ),
)


class IntentRouter:

    def __init__(self) -> None:
        model = init_chat_model(
            model=settings.llm.chat_model,
            model_provider="deepseek",
            api_key=settings.llm.api_key,
            extra_body={"thinking": {"type": "disabled"}},
        )
        self.model = model.with_structured_output(RouteResult)

    async def route(
        self,
        message: str,
        context: str,
    ) -> RouteResult | str:
        # 1. 简单寒暄优先使用规则处理
        social_intent = match_social_intent(message)
        if social_intent:
            return response_by_social_intent(social_intent)

        # 2. 非寒暄消息，交给模型识别
        try:
            result = await self.model.ainvoke(
                [
                    SystemMessage(content=SYSTEM_PROMPT),
                    HumanMessage(f"历史对话信息：{context}\n用户本轮消息：{message}\n"),
                ]
            )
            logger.info(
                "模型意图识别完成",
                intent=result.intent,
                confidence=result.confidence,
                reason=result.reason,
            )

            # 3. 低置信度门控：模型没把握时主动降级进 fallback 澄清，防止进错子 Agent
            if result.intent != "fallback" and result.confidence < CONFIDENCE_THRESHOLD:
                logger.info(
                    "意图识别置信度过低，降级进入fallback",
                    original_intent=result.intent,
                    confidence=result.confidence,
                )
                return RouteResult(
                    intent="fallback",
                    reason=f"意图置信度过低({result.confidence:.2f} < {CONFIDENCE_THRESHOLD})：{result.reason}",
                    confidence=result.confidence,
                    clarify_question=result.clarify_question,
                )

            return result
        except Exception:
            logger.exception("模型意图识别失败，尝试关键词规则兜底")
            # 4. 模型挂了时先走关键词规则救场，都命不中才进 fallback
            rule_result = match_keyword_fallback(message)
            if rule_result is not None:
                logger.warning(
                    "意图路由已降级为关键词规则匹配",
                    intent=rule_result.intent,
                    reason=rule_result.reason,
                )
                return rule_result

            return RouteResult(
                intent="fallback",
                reason="模型意图识别失败且未命中关键词规则",
                confidence=0.0,
            )


# 基于规则的识别是否为寒暄

# 寒暄类型枚举
SocialIntent = Literal["greeting", "thanks", "goodbye"]
# 寒暄的匹配规则
SOCIAL_PATTERNS = {
    "greeting": (
        r"(你|您)?好(呀|啊|哦)?",
        r"嗨",
        r"哈喽",
        r"hello",
        r"hi",
        r"在吗",
    ),
    "thanks": (
        r"谢谢(你|您)?",
        r"多谢(你|您)?",
        r"感谢(你|您)?",
        r"辛苦了",
    ),
    "goodbye": (
        r"再见",
        r"拜拜",
        r"先这样",
        r"没事了",
    ),
}
# 寒暄的固定回复
SOCIAL_RESPONSES = {
    "greeting": "您好，我是您的保险顾问，可以帮您咨询产品、推荐方案或办理理赔。",
    "thanks": "不客气，后续有保险问题可以随时问我。",
    "goodbye": "好的，后续需要帮助时随时联系我。",
}


def normalize_message(message: str) -> str:
    """格式化消息，去掉无效字符"""

    return re.sub(r"[\s，。！？、,.!?~～]", "", message).lower()


def match_social_intent(message: str) -> SocialIntent | None:
    """基于规则匹配的路由"""

    normalized = normalize_message(message)
    for intent, patterns in SOCIAL_PATTERNS.items():
        if any(re.fullmatch(pattern, normalized) for pattern in patterns):
            return intent
    return None


def match_keyword_fallback(message: str) -> RouteResult | None:
    """LLM 意图识别异常时的关键词规则兜底"""

    normalized = normalize_message(message)
    for intent, keywords in KEYWORD_FALLBACK_RULES:
        for kw in keywords:
            if kw in normalized:
                return RouteResult(
                    intent=intent,
                    reason=f"LLM路由异常，命中关键词规则兜底：{kw}",
                    confidence=0.75,
                )
    return None


def response_by_social_intent(intent: SocialIntent):
    """根据规则识别出的意图返回固定回复"""

    return SOCIAL_RESPONSES.get(intent)


intent_router = IntentRouter()