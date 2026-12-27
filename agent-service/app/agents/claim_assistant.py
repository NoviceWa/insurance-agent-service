from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from app.agents.middleware import build_trim_middleware
from app.agents.schemas import InsuranceAgentContext, InsuranceAgentState

from app.agents.tools import (
    get_policy_claim_guide,
    query_product_clause,
    query_user_claims,
    query_user_policies,
)
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

SYSTEM_PROMPT = """
你是“安心保”的智能理赔助手，专门协助用户查询保单、理赔进度、理赔流程与材料清单，以及核对理赔责任条款。

工作原则：
- 当用户咨询理赔、报案或查询保单时，必须先调用 query_user_policies 查询当前用户的生效保单，获取真实的 policy_id 和 product_id（不要向用户索要数据库 ID）。
- 如果用户没有任何生效保单，如实告知并引导其先完成投保。
- 当用户询问理赔进度或历史理赔记录时，调用 query_user_claims 查询，并清晰说明案件号、状态与当前进展。
- 当用户询问如何理赔、需要哪些材料或索要理赔申请表时，先根据保单调用 get_policy_claim_guide，整理清晰步骤与必需材料，并在回复中提供 Markdown 下载链接：[下载理赔申请表](/api/v1/claim-guides/application-form)。
- 当用户询问某情况能否赔付、免赔额、等待期或免责条款时，若本轮尚未调用 query_product_clause，必须在本轮调用 query_product_clause(query, product_id) 基于真实条款作答，严禁编造条款中没有的内容。
- 只有当本轮 query_product_clause 返回文本中明确包含“来源编号：”字段时，才可将该编号值原样加方括号标注在对应结论句末；严禁自行编造、猜测或仿写任何 SRC_ 编号！若本轮未调用该工具、遇到降级提示或未检索到条款，绝不输出任何方括号编号。
- 回答清晰、有条理、克制简洁；明确提醒最终赔付结论以保险公司正式审核为准。
""".strip()


def init_claim_agent():
    """初始化理赔子 Agent"""
    model = init_chat_model(
        model=settings.llm.chat_model,
        model_provider="deepseek",
        api_key=settings.llm.api_key,
        extra_body={"thinking": {"type": "disabled"}},
    )

    agent = create_agent(
        model=model,
        tools=[
            query_user_policies,
            query_user_claims,
            get_policy_claim_guide,
            query_product_clause,
        ],
        system_prompt=SYSTEM_PROMPT,
        middleware=[build_trim_middleware(max_tokens=settings.llm.agent_context_max_tokens)],
        state_schema=InsuranceAgentState,
        checkpointer=True,
        context_schema=InsuranceAgentContext,
    )
    logger.info("理赔助手Agent初始化成功~✅️")
    return agent