"""管理在线条款检索和离线文档入库的资源。"""

from __future__ import annotations

import threading
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

import httpx
from langchain_ollama import OllamaEmbeddings
from langchain_community.embeddings import DashScopeEmbeddings
from langchain_milvus import Milvus, BM25BuiltInFunction

from app.core.config import settings
from app.core.logging import get_logger
from app.rag.retriever import ParentChunkRetriever

if TYPE_CHECKING:
    from app.rag.pipeline import RAGPipeline


logger = get_logger(__name__)

_lock = threading.Lock()
_vector_store: Milvus | None = None
_http_client: httpx.AsyncClient | None = None
_retriever: ParentChunkRetriever | None = None
_rag_pipeline = None


def _get_vector_store() -> Milvus:
    """在持有 _lock 时创建或复用向量库。"""
    global _vector_store

    if _vector_store is None:
        # 1. 创建向量模型。
        embeddings = OllamaEmbeddings(
            model=settings.rag.embedding_model,
            dimensions=settings.rag.embedding_dimensions,
            base_url=settings.rag.ollama_base_url,
        )
        # embeddings = DashScopeEmbeddings(
        #     model=settings.rag.embedding_model,
        #     # base_url = settings.rag.dashscope_base_url,
        #     dashscope_api_key=settings.rag.dashscope_api_key
        # )

        # 2. 连接 Milvus，供在线检索和离线入库复用。
        _vector_store = Milvus(
            embedding_function=embeddings,
            collection_name=settings.rag.milvus_collection,
            builtin_function=BM25BuiltInFunction(analyzer_params={"type": "chinese"}),
            vector_field=["dense", "sparse"],
            connection_args={"uri": settings.rag.milvus_url, "timeout": 5},
            timeout=5,
            auto_id=True,
        )

    return _vector_store


def init_rag() -> ParentChunkRetriever:
    global _http_client, _retriever

    with _lock:
        if _retriever is None:
            # 1. 先连接向量库，连接失败时留给后续请求重试。
            vector_store = _get_vector_store()

            # 2. 为当前进程创建共用的精排客户端。
            if _http_client is None:
                _http_client = httpx.AsyncClient(timeout=30)

            # 3. 创建在线检索器。
            _retriever = ParentChunkRetriever(vector_store, http_client=_http_client)
            logger.info("RAG检索组件初始化成功~✅️")

        return _retriever


def get_retriever() -> ParentChunkRetriever:
    retriever = _retriever
    return retriever if retriever is not None else init_rag()


def get_rag_pipeline() -> RAGPipeline:
    global _rag_pipeline

    with _lock:
        if _rag_pipeline is None:
            from app.rag.pipeline import RAGPipeline

            _rag_pipeline = RAGPipeline(_get_vector_store())

        return _rag_pipeline


async def close_rag() -> None:
    global _rag_pipeline, _retriever, _http_client, _vector_store

    # 1. 取出已创建的资源并清空缓存，在锁外执行关闭。
    with _lock:
        pipeline, http_client, vector_store = _rag_pipeline, _http_client, _vector_store
        _rag_pipeline = _retriever = _http_client = _vector_store = None

    if pipeline is None and http_client is None and vector_store is None:
        return

    # 2. 回调按注册的逆序执行：入库组件、精排客户端、Milvus。
    async with AsyncExitStack() as stack:
        if vector_store is not None:
            stack.callback(vector_store.client.close)
            # aclient 属性可能新建客户端，这里只关闭已经存在的实例。
            async_client = getattr(vector_store, "_async_milvus_client", None)
            if async_client is not None:
                stack.push_async_callback(async_client.close)
        if http_client is not None:
            stack.push_async_callback(http_client.aclose)
        if pipeline is not None:
            stack.callback(pipeline.close)

    logger.info("RAG资源已关闭")


__all__ = ["init_rag", "get_retriever", "get_rag_pipeline", "close_rag"]