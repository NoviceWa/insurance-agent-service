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

@router.post(
    "",
    response_class=EventSourceResponse,
    dependencies=[Depends(rate_limit("chat", max_requests=20, window_seconds=60))],
)
async def chat(
    request: ChatRequest,
    user_id: Annotated[int, Depends(get_current_user_id)],
    service: ChatService=Depends(get_chat_service)
):
    # Generator, 用yield不断生成内容，形成动态列表
    async for sse in service.stream_chat(user_id, request):
        yield sse