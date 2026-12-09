"""Тесты для всех сценариев чат-сервиса."""

import asyncio

import pytest

from api.schemas import ChatResponse as LLMChatResponse
from llm.base_provider import BaseLLMProvider
from services.chat_service import FALLBACK_REPLY, ChatService
from services.exceptions import LLMError, LLMParseError, ValidationError
from utils.cache import TTLCache

# ============================================================
# Мок-провайдер для тестов
# ============================================================

class MockLLMProvider(BaseLLMProvider):
    """Мок, который возвращает заданный ответ."""

    model_name = "MockLLM"
    temperature = 0.7
    max_tokens = 2000

    def __init__(
        self,
        return_value: str = "OK",
        raise_error: bool = False,
        raise_parse_error: bool = False,
    ):
        self.return_value = return_value
        self.raise_error = raise_error
        self.raise_parse_error = raise_parse_error
        self.call_count = 0
        self.last_messages: list[dict[str, str]] | None = None

    async def generate(self, messages: list[dict[str, str]]) -> str:
        self.call_count += 1
        self.last_messages = messages
        if self.raise_error:
            raise LLMError("Network error")
        if self.raise_parse_error:
            raise LLMParseError("Invalid JSON response")
        return self.return_value

    async def close(self) -> None:
        pass


# ============================================================
# Фикстуры
# ============================================================

@pytest.fixture
def cache() -> TTLCache:
    return TTLCache(default_ttl=600)


@pytest.fixture
def mock_provider() -> MockLLMProvider:
    return MockLLMProvider(return_value="Ответ от LLM")


@pytest.fixture
def service(cache: TTLCache, mock_provider: MockLLMProvider) -> ChatService:
    return ChatService(
        llm_provider=mock_provider,
        cache=cache,
        max_message_length=1000,
    )


# ============================================================
# Сценарий 1: корректный запрос → ожидаемый ответ
# ============================================================

class TestCorrectRequest:
    """Сценарий: корректный запрос → ожидаемый ответ."""

    def test_chat_returns_response(self, service: ChatService):
        """Корректный запрос возвращает ChatResponse."""
        result = asyncio.run(service.chat("Привет"))
        assert isinstance(result, LLMChatResponse)
        assert result.reply == "Ответ от LLM"
        assert result.cached is False
        assert result.fallback is False

    def test_llm_called_once(self, service: ChatService):
        """LLM вызывается ровно один раз."""
        asyncio.run(service.chat("Привет"))
        assert service._llm.call_count == 1

    def test_response_not_cached(self, service: ChatService):
        """Ответ первого запроса не помечен как кэшированный."""
        result = asyncio.run(service.chat("Привет"))
        assert result.cached is False
        assert result.fallback is False

    def test_message_too_long_raises_validation(self, service: ChatService):
        """Сообщение > 1000 символов вызывает ValidationError."""
        long_msg = "x" * 1001
        with pytest.raises(ValidationError, match="слишком длинное"):
            asyncio.run(service.chat(long_msg))

    def test_message_at_limit_ok(self, service: ChatService):
        """Сообщение ровно 1000 символов — валидно."""
        result = asyncio.run(service.chat("a" * 1000))
        assert result.reply == "Ответ от LLM"
        assert result.fallback is False


# ============================================================
# Сценарий 2: некорректный ввод → ошибка валидации
# ============================================================

class TestValidationErrors:
    """Сценарий: некорректный ввод → ошибка валидации."""

    def test_empty_message(self, service: ChatService):
        with pytest.raises(ValidationError, match="не может быть пустым"):
            asyncio.run(service.chat(""))

    def test_whitespace_only(self, service: ChatService):
        with pytest.raises(ValidationError, match="не может быть пустым"):
            asyncio.run(service.chat("   \n\t  "))


# ============================================================
# Сценарий 3: сбой сети → fallback
# ============================================================

class TestNetworkFailure:
    """Сценарий: эмуляция сбоя сети → fallback-ответ."""

    def test_fallback_on_llm_error(self, cache: TTLCache):
        """При ошибке LLM возвращается fallback-ответ с fallback=True."""
        failing_provider = MockLLMProvider(raise_error=True)
        service = ChatService(llm_provider=failing_provider, cache=cache)

        result = asyncio.run(service.chat("Привет"))
        assert isinstance(result, LLMChatResponse)
        assert result.reply == FALLBACK_REPLY
        assert result.fallback is True

    def test_fallback_not_cached(self, cache: TTLCache):
        """Fallback-ответ НЕ кэшируется."""
        failing_provider = MockLLMProvider(raise_error=True)
        service = ChatService(llm_provider=failing_provider, cache=cache)

        result1 = asyncio.run(service.chat("Привет"))
        result2 = asyncio.run(service.chat("Привет"))

        assert result1.reply == result2.reply
        # Повторный запрос снова идёт к LLM, т.к. fallback не кэшируется
        assert result2.cached is False
        assert result2.fallback is True
        assert failing_provider.call_count == 2

    def test_fallback_still_post_processed(self, cache: TTLCache):
        """Fallback-ответ проходит пост-обработку."""
        failing_provider = MockLLMProvider(raise_error=True)
        service = ChatService(llm_provider=failing_provider, cache=cache)

        result = asyncio.run(service.chat("Привет"))
        # Пост-обработка удаляет лишние пробелы
        assert "  " not in result.reply

    def test_parse_error_triggers_fallback(self, cache: TTLCache):
        """LLMParseError (наследник LLMError) тоже вызывает fallback."""
        failing_provider = MockLLMProvider(raise_parse_error=True)
        service = ChatService(llm_provider=failing_provider, cache=cache)

        result = asyncio.run(service.chat("Привет"))
        assert result.reply == FALLBACK_REPLY
        assert result.fallback is True
        assert failing_provider.call_count == 1


# ============================================================
# Сценарий 4: повторный запрос → ответ из кеша
# ============================================================

class TestCacheHit:
    """Сценарий: повторный идентичный запрос → ответ из кеша."""

    def test_second_request_from_cache(self, service: ChatService):
        """Второй запрос берёт ответ из кеша."""
        asyncio.run(service.chat("Привет"))
        result = asyncio.run(service.chat("Привет"))

        assert result.cached is True
        assert result.reply == "Ответ от LLM"
        assert result.fallback is False

    def test_llm_not_called_second_time(self, service: ChatService):
        """LLM не вызывается повторно для кэшированного запроса."""
        asyncio.run(service.chat("Привет"))
        asyncio.run(service.chat("Привет"))

        assert service._llm.call_count == 1

    def test_different_messages_not_cached(self, service: ChatService):
        """Разные запросы не берутся из кеша."""
        asyncio.run(service.chat("Привет"))
        result = asyncio.run(service.chat("Пока"))

        assert result.cached is False
        assert result.fallback is False
        assert service._llm.call_count == 2

    def test_case_sensitive_message_cached(self, cache: TTLCache, mock_provider: MockLLMProvider):
        """Разная регистрация → разные ключи кеша."""
        service = ChatService(llm_provider=mock_provider, cache=cache)

        asyncio.run(service.chat("ПРИВЕТ"))
        result = asyncio.run(service.chat("привет"))

        # Разная регистрация — разные ключи, не берётся из кеша
        assert result.cached is False
        assert result.fallback is False
        assert mock_provider.call_count == 2

    def test_cache_ttl_expires(self, cache: TTLCache, mock_provider: MockLLMProvider):
        """После истечения TTL запрос идёт к LLM."""
        cache_with_short_ttl = TTLCache(default_ttl=0.1)  # 100 мс
        service = ChatService(llm_provider=mock_provider, cache=cache_with_short_ttl)

        asyncio.run(service.chat("Привет"))
        assert mock_provider.call_count == 1

        # Ждём истечения TTL
        asyncio.run(asyncio.sleep(0.2))

        asyncio.run(service.chat("Привет"))
        # Должен быть второй вызов LLM
        assert mock_provider.call_count == 2


# ============================================================
# Сценарий 5: кеш с ограничением размера
# ============================================================

class TestCacheSizeLimit:
    """Тесты ограничения размера кеша."""

    def test_cache_evicts_old_entries(self):
        """При превышении max_size удаляются старые записи."""
        small_cache = TTLCache(default_ttl=600, max_size=3)

        small_cache.set("a", "value_a")
        small_cache.set("b", "value_b")
        small_cache.set("c", "value_c")
        assert len(small_cache) == 3

        # Добавляем четвёртый — должен удалиться самый старый
        small_cache.set("d", "value_d")
        assert len(small_cache) == 3

        # "a" удалён, "b" доступен
        assert small_cache.get("a") is None
        assert small_cache.get("b") == "value_b"

    def test_cleanup_removes_expired(self):
        """cleanup() удаляет все просроченные записи."""
        short_cache = TTLCache(default_ttl=0.1, max_size=100)

        short_cache.set("key1", "val1")
        short_cache.set("key2", "val2")
        assert len(short_cache) == 2

        # Ждём истечения TTL
        asyncio.run(asyncio.sleep(0.2))

        removed = short_cache.cleanup()
        assert removed == 2
        assert len(short_cache) == 0
