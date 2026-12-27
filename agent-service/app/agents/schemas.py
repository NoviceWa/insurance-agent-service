from dataclasses import dataclass
from typing import Annotated, Any, Literal, NotRequired

from langchain.agents import AgentState
from pydantic import BaseModel, Field


@dataclass(frozen=True)
class InsuranceAgentContext:
    """保险顾问Agent运行时上下文"""

    user_id: int


# 路由意图常量
Intent = Literal[
    "chitchat",
    "recommendation_plan",
    "claim",
    "human_handoff",
    "fallback",
]


class RouteResult(BaseModel):
    """意图识别结果"""

    intent: Intent = Field(description="本轮消息应该进入的工作流")
    reason: str = Field(description="判断该意图的理由")
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="对该意图判断的置信度，范围 0.0 到 1.0；信息越模糊分数越低",
    )
    clarify_question: str | None = Field(
        default=None,
        description="当意图不确定或置信度低于 0.6 时，向用户提出的一句简短澄清问题；意图明确时填 null",
    )


AdditionalInfo = dict[str, Any]


def merge_additional_info(
    left: dict[str, AdditionalInfo] | None,
    right: dict[str, AdditionalInfo] | None,
) -> dict[str, AdditionalInfo]:
    """按照AI消息id合并引用信息"""
    return {**(left or {}), **(right or {})}


class InsuranceAgentState(AgentState):
    """保险顾问主Graph与子Agent共享状态"""

    active_workflow: NotRequired[Intent]     # 本轮对话激活的工作流
    previous_workflow: NotRequired[Intent]   # 上一轮对话激活的工作流
    additional_info: NotRequired[            # 记录AI回答中的引用来源信息
        Annotated[
            dict[str, AdditionalInfo],
            merge_additional_info,
        ]
    ]
    memory_summary: NotRequired[str]         # 早期历史对话的结构化滚动摘要
    summarized_count: NotRequired[int]       # 已压缩进摘要的历史消息条数（水位线游标）
    fallback_count: NotRequired[int]         # 连续触发 fallback 的次数（用于自动转人工升级）
    fallback_reason: NotRequired[str]        # 最近一次触发 fallback 的原因
    clarify_question: NotRequired[str]       # 路由器生成的动态澄清问题