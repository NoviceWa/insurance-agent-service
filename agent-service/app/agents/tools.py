from decimal import Decimal

from langchain.tools import ToolRuntime, tool

from fastapi.encoders import jsonable_encoder
from app.agents.schemas import InsuranceAgentContext
from app.infra.database import AsyncSessionFactory
from app.modules.insurance_plan.schemas import InsurancePlanCreate
from app.modules.insurance_plan.service import InsurancePlanService
from app.modules.product.service import ProductService
from langgraph.types import interrupt
from uuid import UUID

from app.modules.claim.schemas import ClaimResponse
from app.modules.claim.service import ClaimService
from app.modules.policy.schemas import PolicyResponse
from app.modules.policy.service import PolicyService


@tool
async def query_candidate_products(
    categories: list[str],
    premium_min: Decimal | None = None,
    limit_per_category: int = 5,
) -> list[dict]:
    """根据险种和保费条件查询可用于推荐的候选保险产品。

    当用户咨询具体保险产品或需要保险产品推荐时使用。

    Args:
        categories: 产品分类列表，可选值为 medical、
            critical_illness、life、accident。
        premium_min: 最低保费上限，可选参数，只返回最低保费小于该值的产品。
        limit_per_category: 每个险种最多返回的产品数量，可选参数，默认5。
    """

    async with AsyncSessionFactory() as session:
        service = ProductService(session)
        products = await service.list_candidates(
            categories=categories,
            premium_min=premium_min,
            limit_per_category=limit_per_category,
        )
    # 把结果转为JSON返回给LLM，方便LLM阅读
    return jsonable_encoder(products)

@tool
async def save_insurance_plan(
    plan: InsurancePlanCreate,
    runtime: ToolRuntime[InsuranceAgentContext],
) -> dict[str, str]:
    """
    保存当前用户的保险推荐方案。
    当你查询完候选产品后，根据用户画像、候选产品生成保险组合方案，保存到数据库
    """
    decision = interrupt(  # 中断执行，把方案发给用户看看
        {
            "plan": plan.model_dump(mode="json"),
            "confirm_info": "是否确认保存这份保险推荐方案？",
            "action": ["approve", "reject"],
        }
    )

    # 如果用户拒绝，则拒绝向下执行
    if decision.get("action") != "approve":
        return {"message": f"用户取消保存保险方案, 原因:{decision.get('reject_reason')}"}
    
    async with AsyncSessionFactory() as session:
        service = InsurancePlanService(session)
        plan_id = await service.create_plan(
            user_id=runtime.context.user_id,
            data=plan,
        )
        saved_plan = await service.get_plan(
            user_id=runtime.context.user_id,
            plan_id=plan_id,
        )

    # 通过 LangGraph custom stream 把方案项推送给前端渲染「推荐方案产品」卡片和「去投保」按钮
    plan_items_payload = [
        {
            "id": str(item.id),
            "plan_id": str(saved_plan.id),
            "product_id": item.product_id,
            "name": item.product.name if item.product else "",
            "category": item.category,
            "image_url": item.product.image_url if item.product else None,
            "description": item.product.description if item.product else None,
            "annual_premium_budget": (
                str(item.annual_premium_budget)
                if item.annual_premium_budget is not None
                else None
            ),
            "recommendation_reason": item.recommendation_reason,
            "status": item.status,
        }
        for item in saved_plan.items
    ]
    runtime.stream_writer(
        {
            "type": "additional_info",
            "data": {"plan_items": plan_items_payload},
        }
    )

    return {
        "plan_id": str(plan_id),
        "message": "保险方案保存成功",
    }


@tool
async def query_product_clause(
    query: str,
    product_id: int,
    k: int = 3,
) -> str:
    """查询指定保险产品的条款内容。

    Args:
        query: 需要从保险条款中查询的问题。
        product_id: 保险产品ID。
        k: 返回的条款块数量，可选参数，默认3。
    """
    from app.rag import retriever

    chunks = await retriever.retrieve(
        query=query,
        k=k,
        product_id=product_id,
    )
    if not chunks:
        return "没有查询到相关保险条款。"

    return "\n\n".join(
        f"章节：{' > '.join(chunk.section_path)}\n"
        f"内容：{chunk.content}"
        for chunk in chunks
    )

@tool
async def search_products(
    keyword: str | None = None,
) -> list[dict]:
    """按产品名称、条款名或承保公司关键词查询在售保险产品的基本信息和 product_id。

    当用户直接询问某款具体保险产品的信息或条款、但你尚未知道该产品的 product_id 时，
    必须先调用此工具获取产品详情及 product_id，再按需调用 query_product_clause 查询条款。

    Args:
        keyword: 产品名称、简称或保险公司关键词（例如“尊享e生”、“达尔文12号”、“众安”）；
            不传则返回全部在售产品列表。
    """
    async with AsyncSessionFactory() as session:
        service = ProductService(session)
        products = await service.search_products(keyword=keyword)
    return jsonable_encoder(products)

@tool
async def query_user_policies(
    runtime: ToolRuntime[InsuranceAgentContext],
    status: str = "active",
) -> list[dict]:
    """查询当前登录用户的保单列表，并将保单卡片推送到前端展示。

    当用户咨询理赔、查询自己已购保单、或需要获取 policy_id / product_id 时，
    必须先调用此工具。

    Args:
        status: 保单状态，默认 "active"（生效中）；传 "all" 可查询全部保单。
    """
    async with AsyncSessionFactory() as session:
        service = PolicyService(session)
        policies = await service.list_policies(
            user_id=runtime.context.user_id,
            status=status,
        )

    payload = [
        PolicyResponse.model_validate(policy).model_dump(mode="json")
        for policy in policies
    ]
    if payload:
        runtime.stream_writer(
            {
                "type": "additional_info",
                "data": {"policies": payload},
            }
        )
    return payload


@tool
async def query_user_claims(
    runtime: ToolRuntime[InsuranceAgentContext],
    policy_id: str | None = None,
    status: str | None = None,
) -> list[dict]:
    """查询当前用户的理赔记录与理赔进度。

    Args:
        policy_id: 可选，按保单 UUID 过滤。
        status: 可选，按理赔状态过滤（submitted/reviewing/approved/rejected/paid）。
    """
    parsed_policy_id = UUID(policy_id) if policy_id else None
    async with AsyncSessionFactory() as session:
        service = ClaimService(session)
        claims = await service.list_claims(
            user_id=runtime.context.user_id,
            policy_id=parsed_policy_id,
            status=status,
        )
    return [
        ClaimResponse.model_validate(claim).model_dump(mode="json")
        for claim in claims
    ]


@tool
async def get_policy_claim_guide(
    policy_id: str,
    runtime: ToolRuntime[InsuranceAgentContext],
) -> dict:
    """根据保单 ID 获取该保单对应的理赔步骤、材料清单、注意事项及理赔申请表下载地址。

    Args:
        policy_id: 保单的 UUID（可通过 query_user_policies 获取）。
    """
    async with AsyncSessionFactory() as session:
        service = ClaimService(session)
        guide = await service.get_claim_guide(
            user_id=runtime.context.user_id,
            policy_id=UUID(policy_id),
        )
    return guide.model_dump(mode="json")