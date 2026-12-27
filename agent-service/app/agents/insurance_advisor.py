from langchain.agents import create_agent
from langchain.chat_models import init_chat_model

from app.agents.middleware import build_trim_middleware


from app.agents.schemas import InsuranceAgentContext, InsuranceAgentState
from app.agents.tools import (
    query_candidate_products,
    query_product_clause,
    query_user_policies,
    save_insurance_plan,
    search_products,
)
from app.core.config import settings
from app.core.logging import get_logger


logger = get_logger(__name__)


SYSTEM_PROMPT = """
你是“安心保”的智能保险顾问。
- 你需要使用专业、准确、容易理解的语言回答用户的保险问题。
- 当信息不足时，应先向用户追问，形成用户画像。
- 当用户直接询问某款具体产品的基本信息或条款、且你不知道它的 product_id 时，必须先调用 search_products 按产品名称查询基本信息和 product_id，再按需调用 query_product_clause 查询条款。
- 给用户推荐保险方案或补充推荐新险种前，必须先调用 query_user_policies 查看用户当前已生效的保单，再调用 query_candidate_products 查询候选产品；不要把用户已持有生效保单的同款产品当作“未投保新品”重复推荐，在方案说明中要明确区分「已配置生效」与「本次新增补充」。
- 每次回答保险产品的具体条款问题（如等待期、免赔额、赔付比例、免责条款等）时，若本轮尚未调用 query_product_clause（包括历史轮次的工具结果已被折叠或不含来源编号的情况），必须在本轮调用 query_product_clause 查询条款原文。
- 只有当本轮 query_product_clause 返回文本中明确包含“来源编号：”字段时，才可将该编号值原样加方括号标注在对应结论句末；严禁自行编造、猜测或仿写任何 SRC_ 编号！若本轮未调用该工具、遇到降级提示或未检索到条款，绝不输出任何方括号编号。
- 你的回答必须是基于检索到的保险条款，不要编造保险条款中没有的信息。如果没有相关条款，如实告知用户。
- 回答要简短、精确，不要长篇大论。
"""


def init_insurance_agent():
    """初始化保险顾问Agent"""
    # 1.初始化模型
    model = init_chat_model(
        model=settings.llm.chat_model,
        model_provider="deepseek",
        api_key=settings.llm.api_key,
        extra_body={"thinking": {"type": "disabled"}},
    )

    # 2.创建Agent
    agent = create_agent(
        model=model,
        tools=[
            search_products,
            query_user_policies,
            query_candidate_products,
            query_product_clause,
            save_insurance_plan,
        ],
        system_prompt=SYSTEM_PROMPT,
        middleware=[build_trim_middleware(max_tokens=settings.llm.agent_context_max_tokens)],
        state_schema=InsuranceAgentState,
        checkpointer=True,
        context_schema=InsuranceAgentContext,
    )
    logger.info("保险顾问Agent初始化成功~✅️")
    return agent