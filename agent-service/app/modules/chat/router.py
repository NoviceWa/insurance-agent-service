from typing import Annotated

from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import APIRouter, Depends, Request
from app.core.rate_limit import rate_limit
from app.core.security import get_current_user_id
from app.infra.database import get_session
from app.modules.chat.schemas import ChatRequest
from .service import ChatService
from fastapi.sse import EventSourceResponse

router = APIRouter(prefix="/api/v1/chat", tags=["对话接口"])


async def get_chat_service(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ChatService:
    return ChatService(
        session=session,
        agent=request.app.state.agent,
    )

async def get_authorized_chat_service(
    payload: ChatRequest,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> ChatService:
    """在进入 EventSourceResponse 流式生成器前完成归属校验，避免异常被包裹进 TaskGroup 变成 500"""
    await service.ensure_thread_owned(user_id, payload.thread_id)
    return service


@router.post(
    "",
    response_class=EventSourceResponse,
    dependencies=[Depends(rate_limit("chat", max_requests=20, window_seconds=60))],
)
async def chat(
    payload: ChatRequest,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: Annotated[ChatService, Depends(get_authorized_chat_service)],
):
    # Generator, 用yield不断生成内容，形成动态列表
    async for sse in service.stream_chat(user_id, payload):
        yield sse