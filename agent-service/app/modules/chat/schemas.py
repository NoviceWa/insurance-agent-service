from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class ChatRequest(BaseModel):
    """基础对话请求"""

    thread_id: UUID
    message: str | None = Field(default=None, min_length=1, max_length=2000)
    decision: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_message_or_decision(self) -> "ChatRequest":
        if self.message is None and self.decision is None:
            raise ValueError("message 和 decision 至少需要提供一个")
        return self