import asyncio
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, close_database, engine
from app.modules.product.models import Product
from app.modules.product.repository import ProductRepository
from app.rag import create_vector_store
from app.rag.models import ParentChunk
from app.rag.pipeline import RAGPipeline


logger = get_logger(__name__)


async def find_all_products() -> list[Product]:
    async with AsyncSessionFactory() as session:
        repository = ProductRepository(session)
        return await repository.find_by_category()


async def main() -> None:
    vector_store = create_vector_store()
    pipeline = RAGPipeline(vector_store)

    try:
        # 确保 PostgreSQL 中 parent_chunks 表已创建
        async with engine.begin() as conn:
            await conn.run_sync(ParentChunk.__table__.create, checkfirst=True)

        products = await find_all_products()
        logger.info("开始构建RAG知识库", product_count=len(products))

        for index, product in enumerate(products, start=1):
            logger.info(
                "开始处理保险产品",
                progress=f"{index}/{len(products)}",
                product_id=product.id,
                product_name=product.name,
            )
            await pipeline.ingest(product)

        logger.info("RAG知识库构建完成", product_count=len(products))
    finally:
        pipeline.close()
        vector_store.client.close()
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
