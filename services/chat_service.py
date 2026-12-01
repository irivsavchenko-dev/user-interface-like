"""Chat service — бизнес-логика обработки запросов."""

from __future__ import annotations

import logging
import re

from config.settings import Settings, get_settings
from llm.base_provider import BaseLLMProvider
from llm.gigachat_provider import GIGACHAT_MODEL, GigaChatProvider
from llm.schemas import ChatRequest, ChatResponse
from services.exceptions import AppError, LLMError, ValidationError
from services.prompt_builder import build_messages
from utils.cache import TTLCache

logger = logging.getLogger(__name__)


FALLBACK_REPLY = (
    "Сервис временно недоступен, попробуйте позже. "
    "Если проблема повторяется — свяжитесь с поддержкой."
)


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
    @staticmethod
    def validate_message(message: str) -> str:
        """Валидация пользовательского сообщения."""
        if not message or not message.strip():
            raise ValidationError("Сообщение не может быть пустым")
        if len(message) > 1000:
            raise ValidationError(
                f"Сообщение слишком длинное (max {1000} символов)"
            )
        return message.strip()

    # ------------------------------------------------------------------
    # Post-processing
    # ------------------------------------------------------------------
    @staticmethod
    def post_process(text: str) -> str:
        """Очистка ответа от LLM."""
        # Удалить лишние пробелы и переносы
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()
        if not text:
            raise AppError("LLM вернул пустой ответ")
        return text

    # ------------------------------------------------------------------
    # Cache key
    # ------------------------------------------------------------------
    @staticmethod
    def _cache_key(message: str, model: str = "GigaChat", temperature: float = 0.7, system_prompt: str = "") -> str:
        """Сформировать уникальный ключ кеша, учитывающий текст запроса, модель и параметры."""
        normalized = " ".join(message.lower().split())
        prompt_hash = system_prompt[:200]  # учитываем системный промпт
        return f"{model}|{temperature}|{prompt_hash}|{normalized}"

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------
    async def chat(self, user_message: str) -> ChatResponse:
        """Обработать запрос пользователя."""
        logger.info("[1/6] Получен запрос: %s", user_message)

        # 1. Валидация
        message = self.validate_message(user_message)
        logger.info("[2/6] Валидация пройдена: %s", message)

        # 2. Проверка кеша
        messages = build_messages(message)
        system_prompt = messages[0]["content"] if messages else ""
        cache_key = self._cache_key(
            message,
            model=GIGACHAT_MODEL,
            temperature=0.7,
            system_prompt=system_prompt,
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            logger.info("[3/6] Cache HIT: %s", message[:50])
            return ChatResponse(reply=cached, cached=True)
        logger.info("[3/6] Cache MISS: %s", message[:50])

        # 3. Формирование промпта
        logger.debug("[4/6] Промпт сформирован, вызов LLM...")
        try:
            reply = await self._llm.generate(ChatRequest(message=message))
            logger.info("[5/6] LLM вернул ответ, длина: %d символов", len(reply))
        except LLMError:
            logger.exception("[5/6] LLM вызов не удалён, fallback")
            reply = self._fallback_reply

        # 4. Пост-обработка
        reply = self.post_process(reply)
        logger.info("[6/6] Пост-обработка завершена, ответ готов")

        # 5. Запись в кеш
        self._cache.set(cache_key, reply)

        return ChatResponse(reply=reply, cached=False)


# ------------------------------------------------------------------
# Factory
# ------------------------------------------------------------------
def get_chat_service(settings: Settings | None = None) -> ChatService:
    """Создать экземпляр ChatService."""
    if settings is None:
        settings = get_settings()

    cache = TTLCache(default_ttl=settings.cache_ttl)
    llm = GigaChatProvider(settings)
    return ChatService(
        llm_provider=llm,
        cache=cache,
        max_message_length=settings.max_message_length,
    )
