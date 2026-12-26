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