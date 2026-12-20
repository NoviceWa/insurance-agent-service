from typing import Any

import dashscope
from langchain_core.embeddings import Embeddings
from requests.exceptions import HTTPError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings


class DashScopeTextEmbeddings(Embeddings):
    """基于阿里云百炼 TextEmbedding 接口的封装（支持 qwen3.7-text-embedding-flash / qwen3.7-text-embedding / text-embedding-v3/v4 等）。"""

    def __init__(
        self,
        model: str = "qwen3.7-text-embedding-flash",
        api_key: str | None = None,
        dimension: int | None = None,
        batch_size: int = 10,
        max_retries: int = 3,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.dimension = dimension
        self.batch_size = batch_size
        self.max_retries = max_retries

    def _call_batch(
        self,
        batch_texts: list[str],
        text_type: str,
    ) -> list[list[float]]:
        retryer = retry(
            reraise=True,
            stop=stop_after_attempt(self.max_retries),
            wait=wait_exponential(multiplier=1, min=1, max=4),
            retry=retry_if_exception_type(HTTPError),
        )

        @retryer
        def _invoke() -> list[list[float]]:
            kwargs: dict[str, Any] = {
                "model": self.model,
                "input": batch_texts,
                "api_key": self.api_key,
                "text_type": text_type,
            }
            if self.dimension is not None:
                kwargs["dimension"] = self.dimension

            resp = dashscope.TextEmbedding.call(**kwargs)
            if resp.status_code == 200:
                items = sorted(
                    resp.output["embeddings"],
                    key=lambda item: item.get("text_index", item.get("index", 0)),
                )
                return [item["embedding"] for item in items]

            if resp.status_code in (400, 401, 403):
                raise ValueError(
                    f"DashScope TextEmbedding 调用失败 "
                    f"(status={resp.status_code}, code={resp.code}): {resp.message}"
                )

            raise HTTPError(
                f"DashScope TextEmbedding 服务异常 "
                f"(status={resp.status_code}, code={resp.code}): {resp.message}",
                response=resp,
            )

        return _invoke()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        results: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            results.extend(self._call_batch(batch, text_type="document"))
        return results

    def embed_query(self, text: str) -> list[float]:
        return self._call_batch([text], text_type="query")[0]


class DashScopeMultiModalEmbeddings(Embeddings):
    """基于阿里云百炼 MultiModalEmbedding 接口的封装（支持 qwen3-vl-embedding 等多模态向量模型）。"""

    def __init__(
        self,
        model: str = "qwen3-vl-embedding",
        api_key: str | None = None,
        dimension: int | None = None,
        batch_size: int = 10,
        max_retries: int = 3,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.dimension = dimension
        self.batch_size = batch_size
        self.max_retries = max_retries

    def _call_batch(self, batch_texts: list[str]) -> list[list[float]]:
        retryer = retry(
            reraise=True,
            stop=stop_after_attempt(self.max_retries),
            wait=wait_exponential(multiplier=1, min=1, max=4),
            retry=retry_if_exception_type(HTTPError),
        )

        @retryer
        def _invoke() -> list[list[float]]:
            kwargs: dict[str, Any] = {
                "model": self.model,
                "input": [{"text": text} for text in batch_texts],
                "api_key": self.api_key,
                "enable_fusion": False,
            }
            if self.dimension is not None:
                kwargs["dimension"] = self.dimension

            resp = dashscope.MultiModalEmbedding.call(**kwargs)
            if resp.status_code == 200:
                items = sorted(
                    resp.output["embeddings"],
                    key=lambda item: item.get("index", 0),
                )
                return [item["embedding"] for item in items]

            if resp.status_code in (400, 401, 403):
                raise ValueError(
                    f"DashScope MultiModalEmbedding 调用失败 "
                    f"(status={resp.status_code}, code={resp.code}): {resp.message}"
                )

            raise HTTPError(
                f"DashScope MultiModalEmbedding 服务异常 "
                f"(status={resp.status_code}, code={resp.code}): {resp.message}",
                response=resp,
            )

        return _invoke()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        results: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            results.extend(self._call_batch(batch))
        return results

    def embed_query(self, text: str) -> list[float]:
        return self._call_batch([text])[0]


def create_embeddings(
    model: str | None = None,
    api_key: str | None = None,
    dimension: int | None = None,
) -> Embeddings:
    """根据 .env / settings 中的 EMBEDDING_MODEL 自动创建对应的百炼 Embedding 实例。"""
    resolved_api_key = api_key or settings.rag.dashscope_api_key
    if not resolved_api_key:
        raise RuntimeError(
            "未配置 DASHSCOPE_API_KEY，请在项目根目录 .env 文件中添加 DASHSCOPE_API_KEY"
        )

    resolved_model = (model or settings.rag.embedding_model).strip()
    lower_name = resolved_model.lower()
    if "-vl-" in lower_name or lower_name.startswith("multimodal") or "vision" in lower_name:
        return DashScopeMultiModalEmbeddings(
            model=resolved_model,
            api_key=resolved_api_key,
            dimension=dimension,
        )

    return DashScopeTextEmbeddings(
        model=resolved_model,
        api_key=resolved_api_key,
        dimension=dimension,
    )
