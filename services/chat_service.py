"""Chat service — бизнес-логика обработки запросов."""

from __future__ import annotations

import logging
import re

from api.schemas import ChatResponse
from config.settings import get_settings
from llm.base_provider import BaseLLMProvider
from llm.gigachat_provider import FALLBACK_REPLY, GigaChatProvider
from services.exceptions import AppError, LLMError, ValidationError
from services.prompt_builder import build_messages
from utils.cache import TTLCache, make_cache_key

logger = logging.getLogger(__name__)


class ChatService:
    """Сервис обработки чат-запросов."""

    def __init__(
        self,
        llm_provider: BaseLLMProvider,
        cache: TTLCache,
        max_message_length: int = 1000,
        fallback_reply: str = FALLBACK_REPLY,
    ) -> None:
        self._llm = llm_provider
        self._cache = cache
        self._max_length = max_message_length
        self._fallback_reply = fallback_reply

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def validate_message(self, message: str) -> str:
        """Валидация пользовательского сообщения."""
        if not message or not message.strip():
            raise ValidationError("Сообщение не может быть пустым")
        if len(message) > self._max_length:
            raise ValidationError(
                f"Сообщение слишком длинное (max {self._max_length} символов)"
            )
        return message.strip()

    # ------------------------------------------------------------------
    # Post-processing
    # ------------------------------------------------------------------
    @staticmethod
    def post_process(text: str) -> str:
        """Бережная очистка ответа от LLM."""
        # Схлопнуть 3+ пустых строк в 2 (безопасно для Markdown)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()
        if not text:
            raise AppError("LLM вернул пустой ответ")
        return text

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------
    async def chat(self, user_message: str) -> ChatResponse:
        """Обработать запрос пользователя."""
        logger.info(
            "[1/6] Запрос: len=%d",
            len(user_message),
        )

        # 1. Валидация
        message = self.validate_message(user_message)
        logger.info("[2/6] Валидация пройдена: len=%d", len(message))

        # 2. Проверка кеша
        messages = build_messages(message)
        system_prompt = messages[0]["content"] if messages else ""
        cache_key = make_cache_key(
            message,
            model=self._llm.model_name,
            temperature=self._llm.temperature,
            system_prompt=system_prompt,
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            logger.info("[3/6] Cache HIT: len=%d", len(message))
            return ChatResponse(reply=cached, cached=True, fallback=False)
        logger.info("[3/6] Cache MISS: len=%d", len(message))

        # 3. Вызов LLM с готовым промптом
        logger.debug("[4/6] Промпт сформирован, вызов LLM...")
        reply: str
        try:
            reply = await self._llm.generate(messages)
            logger.info(
                "[5/6] LLM вернул ответ: len=%d", len(reply)
            )
        except LLMError:
            logger.exception("[5/6] LLM вызов не удалён, fallback")
            reply = self._fallback_reply

        # 4. Пост-обработка
        reply = self.post_process(reply)
        logger.info("[6/6] Пост-обработка завершена, ответ готов: len=%d", len(reply))

        # 5. Запись в кеш (только успешные ответы)
        if reply != self._fallback_reply:
            self._cache.set(cache_key, reply)
        else:
            logger.info("[6/6] Fallback-ответ не кэшируется")

        return ChatResponse(
            reply=reply,
            cached=False,
            fallback=(reply == self._fallback_reply),
        )


# ------------------------------------------------------------------
# Factory
# ------------------------------------------------------------------
def get_chat_service() -> ChatService:
    """Создать экземпляр ChatService."""
    settings = get_settings()

    cache = TTLCache(default_ttl=settings.cache_ttl)
    llm = GigaChatProvider(settings)
    return ChatService(
        llm_provider=llm,
        cache=cache,
        max_message_length=settings.max_message_length,
    )
