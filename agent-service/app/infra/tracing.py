from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.logging import get_logger

if TYPE_CHECKING:
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler


logger = get_logger(__name__)
_lock = threading.Lock()
_client: Langfuse | None = None


def _get_langfuse_client() -> Langfuse | None:
    global _client

    config = settings.langfuse
    if not config.enabled:
        return None
    if not config.public_key or not config.secret_key:
        logger.warning("Langfuse 已启用，但缺少密钥")
        return None

    with _lock:
        if _client is None:
            try:
                # 懒加载
                from langfuse import Langfuse

                _client = Langfuse(
                    public_key=config.public_key,
                    secret_key=config.secret_key.get_secret_value(),
                    base_url=config.base_url,
                    environment=config.environment,
                    timeout=config.timeout,
                )
            except Exception:
                logger.exception("Langfuse 客户端初始化失败")
        return _client


def get_langfuse_handler() -> CallbackHandler | None:
    if not  _get_langfuse_client():
        return None

    try:
        from langfuse.langchain import CallbackHandler

        # 每次请求使用自己的回调，运行状态只保留在本次调用内。
        return CallbackHandler(public_key=settings.langfuse.public_key)
    except Exception:
        logger.exception("Langfuse 回调初始化失败")
        return None


def close_tracing() -> None:
    global _client

    with _lock:
        client = _client
        _client = None

    if not client:
        return

    try:
        client.flush()
    except Exception:
        logger.warning("Langfuse Trace 刷新失败", exc_info=True)

    try:
        client.shutdown()
    except Exception:
        logger.warning("Langfuse 追踪客户端关闭失败", exc_info=True)
    else:
        logger.info("Langfuse追踪客户端已关闭")