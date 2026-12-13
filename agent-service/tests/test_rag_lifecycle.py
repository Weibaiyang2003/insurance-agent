"""验证 RAG 的导入、预热和关闭，不连接真实检索服务。"""

import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from fastapi import FastAPI
from pydantic import SecretStr


class RagLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def test_cold_import_and_close_do_not_initialize(self):
        # 独立进程保证测试的是首次导入，即使其他用例已加载 app.rag。
        script = """
import asyncio
import sys
from unittest.mock import patch

with (
    patch("langchain_ollama.OllamaEmbeddings") as embeddings,
    patch("langchain_milvus.Milvus") as milvus,
    patch.dict(sys.modules, {"app.rag.pipeline": None}),
):
    import app.rag as rag
    import app.rag.models
    assert (rag._vector_store, rag._http_client, rag._retriever, rag._rag_pipeline) == (None,) * 4
    asyncio.run(rag.close_rag())
    embeddings.assert_not_called()
    milvus.assert_not_called()
"""
        subprocess.run([sys.executable, "-X", "utf8", "-c", script], check=True)

    async def test_init_reuses_resources_and_close_releases_them(self):
        import app.rag as rag

        self.addAsyncCleanup(rag.close_rag)
        with (
            patch.object(rag, "OllamaEmbeddings") as embeddings,
            patch.object(rag, "Milvus") as milvus,
            patch.object(rag.httpx, "AsyncClient") as http,
            patch.dict(sys.modules, {"app.rag.pipeline": None}),
        ):
            async_milvus = SimpleNamespace(close=AsyncMock())
            milvus.return_value._async_milvus_client = async_milvus
            http.return_value.aclose = AsyncMock()
            retriever = rag.init_rag()
            self.assertIs(rag.init_rag(), retriever)
            self.assertIs(rag.get_retriever(), retriever)
            embeddings.assert_called_once()
            milvus.assert_called_once()
            http.assert_called_once_with(timeout=30)
            self.assertIsNone(rag._rag_pipeline)

            await rag.close_rag()
            milvus.return_value.client.close.assert_called_once_with()
            async_milvus.close.assert_awaited_once_with()
            http.return_value.aclose.assert_awaited_once_with()
            self.assertEqual(
                (rag._vector_store, rag._http_client, rag._retriever, rag._rag_pipeline),
                (None,) * 4,
            )

    async def test_lifespan_starts_when_rag_warmup_fails(self):
        from app.main import lifespan

        app = FastAPI()
        agent = object()
        # 隔离 Checkpointer 的 setup，避免测试执行数据库迁移。
        with (
            patch("app.infra.database.check_database", AsyncMock()),
            patch("app.infra.database.close_database", AsyncMock()),
            patch("app.infra.checkpointer.init_checkpointer", AsyncMock()),
            patch("app.infra.checkpointer.close_checkpointer", AsyncMock()),
            patch("app.rag.init_rag", side_effect=RuntimeError("模拟 Milvus 不可用")) as init_rag,
            patch("app.rag.close_rag", AsyncMock()) as close_rag,
            patch("app.main.init_insurance_agent", AsyncMock(return_value=agent)),
        ):
            async with lifespan(app):
                self.assertIs(app.state.agent, agent)
            init_rag.assert_called_once_with()
            close_rag.assert_awaited_once_with()

    def test_offline_pipeline_passes_plain_token_to_mineru(self):
        # 隔离 Pipeline 模块导入时设置的代理例外，不调用真实的 MinerU 或 LLM。
        with (
            patch.dict(os.environ),
            patch("app.rag.pipeline.MinerU") as mineru,
            patch("app.rag.pipeline.init_chat_model"),
            patch("app.rag.pipeline.logger"),
        ):
            from app.rag.pipeline import RAGPipeline, settings

            with patch.object(settings.rag, "mineru_token", SecretStr("test-mineru-token")):
                pipeline = RAGPipeline(object())
                pipeline._parse_and_optimize("test.pdf")
            self.assertEqual(mineru.call_args_list, [call("test-mineru-token")] * 2)
