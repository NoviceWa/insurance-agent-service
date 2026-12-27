from collections.abc import AsyncIterator

from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.stream import CustomTransformer
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import AdditionalInfo, InsuranceAgentContext
from app.modules.chat.schemas import ChatRequest
from app.modules.chat_thread.exceptions import ChatThreadNotFoundError
from app.modules.chat_thread.repository import ChatThreadRepository
from langgraph.types import Command


def _merge_additional_chunk(target: AdditionalInfo, chunk: dict) -> None:
    """合并同一轮对话中多次推送的附加卡片数据（如多产品条款对比时合并去重 clause_sources）"""
    for key, value in chunk.items():
        existing = target.get(key)
        if key == "clause_sources" and isinstance(existing, list) and isinstance(value, list):
            seen_ids = {
                item.get("source_id")
                for item in existing
                if isinstance(item, dict) and item.get("source_id")
            }
            for item in value:
                src_id = item.get("source_id") if isinstance(item, dict) else None
                if src_id and src_id in seen_ids:
                    continue
                if src_id:
                    seen_ids.add(src_id)
                existing.append(item)
        else:
            target[key] = value


class ChatService:
    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.repository = ChatThreadRepository(session)
        self.agent = agent
        self._verified_thread: tuple[int, object] | None = None

    async def ensure_thread_owned(self, user_id: int, thread_id) -> None:
        """校验会话是否归属当前用户（在开启 SSE 流之前调用以保证正常返回 HTTP 404）"""
        if self._verified_thread == (user_id, thread_id):
            return
        thread = await self.repository.find_owned(thread_id, user_id)
        if thread is None:
            raise ChatThreadNotFoundError
        self._verified_thread = (user_id, thread_id)

    async def stream_chat(
        self,
        user_id: int,
        request: ChatRequest,
    ) -> AsyncIterator[ServerSentEvent]:
        # 1.校验会话是否属于当前用户
        await self.ensure_thread_owned(user_id, request.thread_id)

        # 2.校验通过后，调用Agent

        # 2.1.准备Agent输入
        if request.decision:
            _input = Command(resume=request.decision)
        else:
            _input = {"messages": [HumanMessage(content=request.message)]}

        config = {"configurable": {"thread_id": str(request.thread_id)}}
        context = InsuranceAgentContext(user_id=user_id)

        # 2.2.使用v3协议获取异步事件流
        stream = await self.agent.astream_events(
            _input,
            config,
            context=context,
            version="v3",
            transformers=[CustomTransformer],
        )

        # 2.2.1.记录AIMessage的ID和引用信息
        final_message_id: str | None = None
        additional_info: AdditionalInfo = {}

        # 2.3.只读取消息中的文本增量
        async for event in stream:
            method = event['method']
            # 判断事件类型，可以是messages、interrupts等等
            if method == 'messages':
                data = event['params']['data'][0]
                if isinstance(data, AIMessage):
                    if data.id:
                        final_message_id = data.id
                    if data.text:
                        yield ServerSentEvent(data=data.text, event="message")
                elif isinstance(data, dict):
                    if data.get('delta') and data['delta'].get('text'):
                        yield ServerSentEvent(data=data['delta'].get('text'), event="message")
                    elif data.get('event') == 'message-start' and data.get('id'):
                        # 第一个消息片段会传递Message的id
                        final_message_id = data.get('id')
    
            if method == 'custom':
                data = event["params"]["data"]
                if isinstance(data, dict) and data.get("type") == "additional_info":
                    chunk_info = data.get("data", {})
                    if isinstance(chunk_info, dict):
                        _merge_additional_chunk(additional_info, chunk_info)
                    yield ServerSentEvent(data=chunk_info, event="additional_info")

        interrupts = await stream.interrupts()
        for item in interrupts:
            yield ServerSentEvent(data=item.value, event="interrupt")

        if final_message_id and additional_info:
            # 将additional_info更新到state中
            await self.agent.aupdate_state(
                config,
                {"additional_info": {final_message_id: additional_info}}
            )
        # 2.4.返回结束标识
        yield ServerSentEvent(data="[DONE]", event="done")