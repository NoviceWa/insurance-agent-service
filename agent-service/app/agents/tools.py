import asyncio
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from langchain.tools import ToolRuntime, tool
from langgraph.types import interrupt

from app.agents.schemas import InsuranceAgentContext
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory
from app.modules.claim.schemas import ClaimResponse
from app.modules.claim.service import ClaimService
from app.modules.insurance_plan.schemas import InsurancePlanCreate
from app.modules.insurance_plan.service import InsurancePlanService
from app.modules.policy.exceptions import PolicyNotFoundError
from app.modules.policy.schemas import PolicyResponse
from app.modules.policy.service import PolicyService
from app.modules.product.exceptions import ProductNotFoundError
from app.modules.product.service import ProductService

logger = get_logger(__name__)

# RAG 条款检索超时时间（秒），防止 Milvus / DashScope 异常拖死整轮对话
RAG_RETRIEVE_TIMEOUT = 15.0


def _parse_uuid(raw_value: str, field_name: str = "policy_id") -> tuple[UUID | None, str | None]:
    """安全解析 UUID，避免 LLM 传入非法格式导致工具直接崩溃"""
    try:
        return UUID(raw_value.strip()), None
    except (ValueError, AttributeError):
        return (
            None,
            f"参数 {field_name}='{raw_value}' 不是合法的 UUID。请先调用 query_user_policies 获取准确的保单 ID 后再重试。",
        )


async def _build_clause_db_fallback(product_id: int) -> str:
    """Milvus 条款知识库不可用时的降级方案：回退读取 PostgreSQL 产品基础信息"""
    try:
        async with AsyncSessionFactory() as session:
            service = ProductService(session)
            product = await service.get_product(product_id)
    except ProductNotFoundError:
        return (
            f"【系统降级提示】条款知识库暂时不可用，且未在产品库中找到 product_id={product_id} 的产品。"
            "请先调用 search_products 核实产品 ID，切勿编造条款内容。"
        )
    except Exception:
        logger.exception("条款检索降级读取数据库也失败", product_id=product_id)
        return (
            "【系统降级提示】条款知识库与产品库当前均暂时不可用。"
            "请向用户致歉并说明服务暂时繁忙，切勿编造任何条款细节，建议稍后重试或回复「转人工」。"
        )

    highlights_text = "；".join(product.highlights) if product.highlights else "暂无"
    return (
        "【系统降级提示：保险条款向量知识库暂时不可用，无法检索精确条款原文。"
        "以下为该产品在数据库中的基础概要信息，请仅据此做概括说明，"
        "严禁编造具体免赔额、等待期、赔付比例或免责细则，并明确提醒用户具体责任以正式保险合同条款为准。】\n"
        f"产品名称：{product.name}\n"
        f"条款名称：{product.clause_name}\n"
        f"承保公司：{product.insurer}\n"
        f"适用人群：{product.target_group or '暂无'}\n"
        f"核心亮点：{highlights_text}\n"
        f"产品简介：{product.description or '暂无'}"
    )

@tool
async def query_candidate_products(
    categories: list[str],
    premium_min: Decimal | None = None,
    limit_per_category: int = 5,
) -> list[dict] | dict[str, Any]:
    """根据险种和保费条件查询可用于推荐的候选保险产品。

    当用户咨询具体保险产品或需要保险产品推荐时使用。

    Args:
        categories: 产品分类列表，可选值为 medical、
            critical_illness、life、accident。
        premium_min: 最低保费上限，可选参数，只返回最低保费小于该值的产品。
        limit_per_category: 每个险种最多返回的产品数量，可选参数，默认5。
    """
    try:
        async with AsyncSessionFactory() as session:
            service = ProductService(session)
            products = await service.list_candidates(
                categories=categories,
                premium_min=premium_min,
                limit_per_category=limit_per_category,
            )
        return jsonable_encoder(products)
    except Exception:
        logger.exception("查询候选保险产品失败", categories=categories)
        return {
            "error": "候选产品查询服务暂时不可用，请向用户致歉并说明服务繁忙，切勿编造任何产品信息。",
        }


@tool
async def save_insurance_plan(
    plan: InsurancePlanCreate,
    runtime: ToolRuntime[InsuranceAgentContext],
) -> dict[str, Any]:
    """
    保存当前用户的保险推荐方案。
    当你查询完候选产品后，根据用户画像、候选产品生成保险组合方案，保存到数据库
    """
    # 注意：interrupt() 底层靠抛出 GraphInterrupt 暂停图执行，绝对不能放进 try/except Exception 中！
    decision = interrupt(
        {
            "plan": plan.model_dump(mode="json"),
            "confirm_info": "是否确认保存这份保险推荐方案？",
            "action": ["approve", "reject"],
        }
    )

    # 如果用户拒绝，则拒绝向下执行
    if not isinstance(decision, dict) or decision.get("action") != "approve":
        reject_reason = decision.get("reject_reason") if isinstance(decision, dict) else None
        return {"saved": False, "message": f"用户取消保存保险方案, 原因:{reject_reason}"}

    try:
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
    except Exception:
        logger.exception("保存保险方案落库失败", user_id=runtime.context.user_id)
        return {
            "saved": False,
            "error": "保存保险方案失败，数据库服务暂时繁忙。请明确告知用户方案尚未保存成功，建议稍后重试，切勿宣称已保存。",
        }

    # 通过 LangGraph custom stream 把方案项推送给前端渲染「推荐方案产品」卡片和「去投保」按钮
    try:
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
    except Exception:
        logger.warning("保险方案已保存，但推送方案卡片失败", plan_id=str(plan_id), exc_info=True)

    return {
        "saved": True,
        "plan_id": str(plan_id),
        "message": "保险方案保存成功",
    }


@tool
async def query_product_clause(
    query: str,
    product_id: int,
    runtime: ToolRuntime[InsuranceAgentContext],
    k: int = 3,
) -> str:
    """查询指定保险产品的条款内容，并将命中的条款原文溯源推送至前端。

    Args:
        query: 需要从保险条款中查询的问题。
        product_id: 保险产品ID。
        k: 返回的条款块数量，可选参数，默认3。
    """
    try:
        from app.rag import retriever

        chunks = await asyncio.wait_for(
            retriever.retrieve(
                query=query,
                k=k,
                product_id=product_id,
            ),
            timeout=RAG_RETRIEVE_TIMEOUT,
        )
    except TimeoutError:
        logger.warning(
            "RAG条款检索超时，降级读取产品库基础信息",
            product_id=product_id,
            timeout=RAG_RETRIEVE_TIMEOUT,
        )
        return await _build_clause_db_fallback(product_id)
    except Exception:
        logger.exception("RAG条款检索失败，降级读取产品库基础信息", product_id=product_id)
        return await _build_clause_db_fallback(product_id)

    if not chunks:
        return "没有查询到相关保险条款。"

    clause_sources = [
        {
            "source_id": f"SRC_{str(chunk.id).replace('-', '')[:8]}",
            "product_id": chunk.product_id,
            "clause_name": chunk.clause_name,
            "section_path": list(chunk.section_path or []),
            "content": chunk.content,
        }
        for chunk in chunks
    ]
    try:
        runtime.stream_writer(
            {
                "type": "additional_info",
                "data": {"clause_sources": clause_sources},
            }
        )
    except Exception:
        logger.warning("条款检索成功，但推送条款溯源卡片失败", product_id=product_id, exc_info=True)

    return "\n\n".join(
        f"来源编号：{src['source_id']}\n"
        f"条款名称：{src['clause_name']}\n"
        f"章节：{' > '.join(src['section_path'])}\n"
        f"内容：{src['content']}"
        for src in clause_sources
    )

@tool
async def search_products(
    keyword: str | None = None,
) -> list[dict] | dict[str, Any]:
    """按产品名称、条款名或承保公司关键词查询在售保险产品的基本信息和 product_id。

    当用户直接询问某款具体保险产品的信息或条款、但你尚未知道该产品的 product_id 时，
    必须先调用此工具获取产品详情及 product_id，再按需调用 query_product_clause 查询条款。

    Args:
        keyword: 产品名称、简称或保险公司关键词（例如“尊享e生”、“达尔文12号”、“众安”）；
            不传则返回全部在售产品列表。
    """
    try:
        async with AsyncSessionFactory() as session:
            service = ProductService(session)
            products = await service.search_products(keyword=keyword)
        return jsonable_encoder(products)
    except Exception:
        logger.exception("搜索保险产品失败", keyword=keyword)
        return {
            "error": "产品搜索服务暂时不可用，请向用户致歉并说明服务繁忙，切勿编造产品信息。",
        }


@tool
async def query_user_policies(
    runtime: ToolRuntime[InsuranceAgentContext],
    status: str = "active",
) -> list[dict] | dict[str, Any]:
    """查询当前登录用户的保单列表，并将保单卡片推送到前端展示。

    当用户咨询理赔、查询自己已购保单、或需要获取 policy_id / product_id 时，
    必须先调用此工具。

    Args:
        status: 保单状态，默认 "active"（生效中）；传 "all" 可查询全部保单。
    """
    try:
        async with AsyncSessionFactory() as session:
            service = PolicyService(session)
            policies = await service.list_policies(
                user_id=runtime.context.user_id,
                status=status,
            )
    except Exception:
        logger.exception("查询用户保单失败", user_id=runtime.context.user_id, status=status)
        return {
            "error": "保单查询服务暂时不可用，请向用户致歉并说明稍后重试，切勿编造保单信息。",
        }

    payload = [
        PolicyResponse.model_validate(policy).model_dump(mode="json")
        for policy in policies
    ]
    if payload:
        try:
            runtime.stream_writer(
                {
                    "type": "additional_info",
                    "data": {"policies": payload},
                }
            )
        except Exception:
            logger.warning("保单查询成功，但推送保单卡片失败", user_id=runtime.context.user_id, exc_info=True)
    return payload


@tool
async def query_user_claims(
    runtime: ToolRuntime[InsuranceAgentContext],
    policy_id: str | None = None,
    status: str | None = None,
) -> list[dict] | dict[str, Any]:
    """查询当前用户的理赔记录与理赔进度。

    Args:
        policy_id: 可选，按保单 UUID 过滤。
        status: 可选，按理赔状态过滤（submitted/reviewing/approved/rejected/paid）。
    """
    parsed_policy_id: UUID | None = None
    if policy_id:
        parsed_policy_id, err = _parse_uuid(policy_id, "policy_id")
        if err:
            return {"error": err}

    try:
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
    except Exception:
        logger.exception("查询用户理赔记录失败", user_id=runtime.context.user_id, policy_id=policy_id)
        return {
            "error": "理赔记录查询服务暂时不可用，请向用户致歉并说明稍后重试，切勿编造理赔进度。",
        }


@tool
async def get_policy_claim_guide(
    policy_id: str,
    runtime: ToolRuntime[InsuranceAgentContext],
) -> dict[str, Any]:
    """根据保单 ID 获取该保单对应的理赔步骤、材料清单、注意事项及理赔申请表下载地址。

    Args:
        policy_id: 保单的 UUID（可通过 query_user_policies 获取）。
    """
    parsed_policy_id, err = _parse_uuid(policy_id, "policy_id")
    if err or parsed_policy_id is None:
        return {"error": err or "无效的保单 ID"}

    try:
        async with AsyncSessionFactory() as session:
            service = ClaimService(session)
            guide = await service.get_claim_guide(
                user_id=runtime.context.user_id,
                policy_id=parsed_policy_id,
            )
        return guide.model_dump(mode="json")
    except PolicyNotFoundError:
        return {
            "error": f"未找到属于当前用户的保单 {policy_id}，请先调用 query_user_policies 核实有效保单 ID。",
        }
    except Exception:
        logger.exception("获取理赔指引失败", user_id=runtime.context.user_id, policy_id=policy_id)
        return {
            "error": "理赔指引服务暂时不可用，请向用户致歉并建议稍后重试或回复「转人工」。",
        }