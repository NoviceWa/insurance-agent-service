from langchain_milvus import BM25BuiltInFunction, Milvus

from app.core.config import settings
from app.rag.embeddings import create_embeddings
from app.rag.retriever import ParentChunkRetriever


def create_vector_store() -> Milvus:
    """按全局配置构建 Milvus 混合检索 VectorStore（在线检索与离线入库共用）"""
    embeddings = create_embeddings(dimension=1024)
    return Milvus(
        embedding_function=embeddings,
        collection_name=settings.rag.collection_name,
        builtin_function=BM25BuiltInFunction(
            analyzer_params={"type": "chinese"}
        ),
        vector_field=["dense", "sparse"],
        connection_args={"uri": settings.rag.milvus_url},
        auto_id=True,
    )


_vector_store = create_vector_store()
retriever = ParentChunkRetriever(_vector_store)


def close_rag() -> None:
    """关闭在线 RAG 向量库连接"""
    _vector_store.client.close()


__all__ = ["create_vector_store", "retriever", "close_rag"]