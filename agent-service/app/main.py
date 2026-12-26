import sys

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents.orchestrator import init_insurance_orchestrator
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
import uvicorn
from contextlib import asynccontextmanager

from app.core.exceptions import ApplicationError
from app.core.middleware import RequestContextMiddleware

# 初始化日志系统
configure_logging(settings.logging.level)
logger = get_logger(__name__)

# 生命周期管理
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"【{settings.app.name}】应用启动中...")
    from app.infra.database import check_database, close_database
    from app.infra.checkpointer import init_checkpointer, close_checkpointer
    from app.agents.insurance_advisor import init_insurance_agent
    from app.rag import close_rag
    try:
        await check_database()
        checkpointer = await init_checkpointer()
        # app.state.agent = init_insurance_agent(checkpointer)
        app.state.agent = init_insurance_orchestrator(checkpointer)
        yield
    finally:
        logger.info("应用关闭中... ")
        close_rag()
        await close_database()
        await close_checkpointer()
        
app = FastAPI(
    title=settings.app.name,
    debug=settings.app.debug,
    lifespan=lifespan,
    docs_url="/docs" if settings.app.debug else None,
    redoc_url="/redoc" if settings.app.debug else None,
    openapi_url="/openapi.json" if settings.app.debug else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.app.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestContextMiddleware)

from app.modules.auth.router import router as auth_router
from app.modules.product.router import router as product_router
from app.modules.pricing.router import router as pricing_router
from app.modules.insurance_plan.router import router as insurance_plan_router
from app.modules.policy.router import router as policy_router
from app.modules.claim.router import router as claim_router
from app.modules.chat_thread.router import router as chat_thread_router
from app.modules.chat.router import router as chat_router

# 创建 app 后注册路由
app.include_router(auth_router)
app.include_router(product_router)
app.include_router(pricing_router)
app.include_router(insurance_plan_router)
app.include_router(policy_router)
app.include_router(claim_router)
app.include_router(chat_thread_router)
app.include_router(chat_router)


@app.get("/health", summary="健康检测接口")
async def health_check() -> dict[str, str]:
    logger.info("执行健康检查")
    return {"status": "ok"}

# 统一处理异常信息，发现是ChatThreadNotFoundError，返回对应的错误状态码和错误信息
@app.exception_handler(ApplicationError)
async def handle_application_error(
    request: Request,
    exc: ApplicationError, # 捕获到的异常（这里用自定义异常基类捕获，所有业务异常都会匹配到）
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code, # 异常中自带status
        content={
            "code": exc.code,        # 异常中自带code
            "message": exc.message,  # 异常中自带message
        },
    )

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=False,
        loop= "asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    )