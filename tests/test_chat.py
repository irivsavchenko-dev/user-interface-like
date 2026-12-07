"""Тесты для всех сценариев чат-сервиса."""

import asyncio

import pytest

from llm.base_provider import BaseLLMProvider
from llm.schemas import ChatRequest as LLMChatRequest
from llm.schemas import ChatResponse as LLMChatResponse
from services.chat_service import FALLBACK_REPLY, ChatService
from services.exceptions import LLMError, ValidationError
from utils.cache import TTLCache

# ============================================================
# Мок-провайдер для тестов
# ============================================================

class MockLLMProvider(BaseLLMProvider):
    """Мок, который возвращает заданный ответ."""

    model_name = "MockLLM"
    temperature = 0.7
    max_tokens = 2000

    def __init__(self, return_value: str = "OK", raise_error: bool = False):
        self.return_value = return_value
        self.raise_error = raise_error
        self.call_count = 0

    async def generate(self, request: LLMChatRequest) -> str:
        self.call_count += 1
        if self.raise_error:
            raise LLMError("Network error")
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

    def test_llm_called_once(self, service: ChatService):
        """LLM вызывается ровно один раз."""
        asyncio.run(service.chat("Привет"))
        assert service._llm.call_count == 1

    def test_response_not_cached(self, service: ChatService):
        """Ответ первого запроса не помечен как кэшированный."""
        result = asyncio.run(service.chat("Привет"))
        assert result.cached is False

    def test_empty_message_raises_validation(self, service: ChatService):
        """Пустое сообщение вызывает ValidationError."""
        with pytest.raises(ValidationError, match="не может быть пустым"):
            asyncio.run(service.chat(""))

    def test_whitespace_message_raises_validation(self, service: ChatService):
        """Только пробелы вызывают ValidationError."""
        with pytest.raises(ValidationError, match="не может быть пустым"):
            asyncio.run(service.chat("   "))

    def test_message_too_long_raises_validation(self, service: ChatService):
        """Сообщение > 1000 символов вызывает ValidationError."""
        long_msg = "x" * 1001
        with pytest.raises(ValidationError, match="слишком длинное"):
            asyncio.run(service.chat(long_msg))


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

    def test_message_exceeds_max_length(self, service: ChatService):
        with pytest.raises(ValidationError, match="слишком длинное"):
            asyncio.run(service.chat("a" * 1001))

    def test_message_at_limit_ok(self, service: ChatService):
        """Сообщение ровно 1000 символов — валидно."""
        result = asyncio.run(service.chat("a" * 1000))
        assert result.reply == "Ответ от LLM"


# ============================================================
# Сценарий 3: сбой сети → fallback
# ============================================================

class TestNetworkFailure:
    """Сценарий: эмуляция сбоя сети → fallback-ответ."""

    def test_fallback_on_llm_error(self, cache: TTLCache):
        """При ошибке LLM возвращается fallback-ответ."""
        failing_provider = MockLLMProvider(raise_error=True)
        service = ChatService(llm_provider=failing_provider, cache=cache)

        result = asyncio.run(service.chat("Привет"))
        assert isinstance(result, LLMChatResponse)
        assert result.reply == FALLBACK_REPLY
        assert "временно недоступен" in result.reply.lower()

    def test_fallback_not_cached(self, cache: TTLCache):
        """Fallback-ответ тоже кэшируется."""
        failing_provider = MockLLMProvider(raise_error=True)
        service = ChatService(llm_provider=failing_provider, cache=cache)

        result1 = asyncio.run(service.chat("Привет"))
        result2 = asyncio.run(service.chat("Привет"))

        assert result1.reply == result2.reply
        assert result2.cached is True

    def test_fallback_still_post_processed(self, cache: TTLCache):
        """Fallback-ответ проходит пост-обработку."""
        failing_provider = MockLLMProvider(raise_error=True)
        service = ChatService(llm_provider=failing_provider, cache=cache)

        result = asyncio.run(service.chat("Привет"))
        # Пост-обработка удаляет лишние пробелы
        assert "  " not in result.reply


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
        assert service._llm.call_count == 2

    def test_normalized_message_cached(self, cache: TTLCache, mock_provider: MockLLMProvider):
        """Одинаковый текст с разной регистрацией берётся из кеша."""
        service = ChatService(llm_provider=mock_provider, cache=cache)

        asyncio.run(service.chat("ПРИВЕТ"))
        result = asyncio.run(service.chat("привет"))

        assert result.cached is True
        assert mock_provider.call_count == 1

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
