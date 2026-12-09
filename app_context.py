"""Глобальные долгоживущие компоненты приложения."""

from __future__ import annotations

import logging

from llm.gigachat_provider import GigaChatProvider
from services.chat_service import ChatService
from utils.cache import TTLCache

_cache: TTLCache | None = None
_llm: GigaChatProvider | None = None
_chat_service: ChatService | None = None


def init_components() -> ChatService:
    """Инициализировать компоненты (вызывается один раз)."""
    global _cache, _llm, _chat_service

    if _chat_service is not None:
        return _chat_service

    from config.settings import get_settings

    settings = get_settings()

    _cache = TTLCache(default_ttl=settings.cache_ttl, max_size=1000)
    _llm = GigaChatProvider(settings)
    _chat_service = ChatService(
        llm_provider=_llm,
        cache=_cache,
        max_message_length=settings.max_message_length,
    )
    return _chat_service


def get_chat_service() -> ChatService:
    """Получить ChatService. Если не инициализирован — инициализирует."""
    if _chat_service is None:
        return init_components()
    return _chat_service


async def shutdown_components() -> None:
    """Освободить ресурсы."""
    global _cache, _llm

    if _llm:
        await _llm.close()
    if _cache:
        cleaned = _cache.cleanup()
        logging.info("Cleanup complete: removed %d expired entries", cleaned)
