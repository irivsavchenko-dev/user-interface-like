"""Интеграционные тесты HTTP API через FastAPI TestClient."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from api.schemas import ChatResponse
from app_context import _chat_service, _llm, _cache
from llm.base_provider import BaseLLMProvider
from llm.gigachat_provider import GigaChatProvider
from services.chat_service import ChatService
from services.exceptions import LLMError, LLMParseError, ValidationError
from utils.cache import TTLCache


# ============================================================
# Мок-провайдер для интеграционных тестов
# ============================================================

class MockLLMProvider(BaseLLMProvider):
    """Мок, эмулирующий различные сценарии LLM."""

    model_name = "MockLLM"
    temperature = 0.7
    max_tokens = 2000

    def __init__(
        self,
        return_value: str = "OK",
        raise_error: bool = False,
        raise_parse_error: bool = False,
        raise_timeout: bool = False,
        raise_429: bool = False,
        return_invalid_json: bool = False,
        fail_first_n: int = 0,
    ):
        self.return_value = return_value
        self.raise_error = raise_error
        self.raise_parse_error = raise_parse_error
        self.raise_timeout = raise_timeout
        self.raise_429 = raise_429
        self.return_invalid_json = return_invalid_json
        self.fail_first_n = fail_first_n
        self.call_count = 0
        self.last_messages: list[dict[str, str]] | None = None

    async def generate(self, messages: list[dict[str, str]]) -> str:
        self.call_count += 1
        self.last_messages = messages

        if self.fail_first_n > 0:
            self.fail_first_n -= 1
            raise LLMError("Temporary failure")

        if self.raise_error:
            raise LLMError("Network error")
        if self.raise_parse_error:
            raise LLMParseError("Invalid JSON response")
        if self.raise_timeout:
            raise LLMError("Timeout")
        if self.raise_429:
            raise LLMError("Rate limit")
        if self.return_invalid_json:
            return "{invalid json"
        return self.return_value

    async def close(self) -> None:
        pass


# ============================================================
# Фикстуры
# ============================================================

@pytest.fixture
def mock_service(cache: TTLCache) -> ChatService:
    """Создать ChatService с моковым провайдером."""
    provider = MockLLMProvider(return_value="Ответ от LLM")
    return ChatService(
        llm_provider=provider,
        cache=cache,
        max_message_length=1000,
    )


@pytest.fixture
def failing_service(cache: TTLCache) -> ChatService:
    """Создать ChatService с провайдером, который всегда падает."""
    provider = MockLLMProvider(raise_error=True)
    return ChatService(
        llm_provider=provider,
        cache=cache,
        max_message_length=1000,
    )


@pytest.fixture
def cache() -> TTLCache:
    return TTLCache(default_ttl=600)


@pytest.fixture
def client(mock_service: ChatService, cache: TTLCache):
    """Создать TestClient с моковым сервисом."""
    # Подменяем глобальные компоненты
    with patch("app_context._chat_service", mock_service), \
         patch("app_context._cache", cache), \
         patch("app_context._llm", mock_service._llm):
        from main import app
        with TestClient(app) as test_client:
            yield test_client


@pytest.fixture
def failing_client(failing_service: ChatService, cache: TTLCache):
    """Создать TestClient с падающим сервисом."""
    with patch("app_context._chat_service", failing_service), \
         patch("app_context._cache", cache), \
         patch("app_context._llm", failing_service._llm):
        from main import app
        with TestClient(app) as test_client:
            yield test_client


# ============================================================
# Сценарий 1: успешный запрос → 200 OK
# ============================================================

class TestSuccessfulRequest:
    """Сценарий: успешный запрос к API."""

    def test_chat_returns_200(self, client: TestClient):
        """Успешный запрос возвращает 200."""
        response = client.post("/chat", json={"message": "Привет"})
        assert response.status_code == 200

    def test_chat_returns_reply(self, client: TestClient):
        """Ответ содержит поле reply."""
        response = client.post("/chat", json={"message": "Привет"})
        data = response.json()
        assert data["reply"] == "Ответ от LLM"
        assert data["cached"] is False
        assert data["fallback"] is False

    def test_request_id_in_response(self, client: TestClient):
        """В ответе присутствует X-Request-ID."""
        response = client.post("/chat", json={"message": "Привет"})
        assert "X-Request-ID" in response.headers
        assert len(response.headers["X-Request-ID"]) == 8

    def test_health_endpoint(self, client: TestClient):
        """Health-check возвращает 200."""
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


# ============================================================
# Сценарий 2: валидация → 422
# ============================================================

class TestValidationErrors:
    """Сценарий: некорректный ввод → 422."""

    def test_empty_message_422(self, client: TestClient):
        """Пустое сообщение возвращает 422."""
        response = client.post("/chat", json={"message": ""})
        assert response.status_code == 422

    def test_missing_message_422(self, client: TestClient):
        """Отсутствие поля message возвращает 422."""
        response = client.post("/chat", json={})
        assert response.status_code == 422

    def test_whitespace_message_422(self, client: TestClient):
        """Только пробелы возвращают 422."""
        response = client.post("/chat", json={"message": "   "})
        assert response.status_code == 422

    def test_message_too_long_422(self, client: TestClient):
        """Сообщение > 1000 символов возвращает 422."""
        long_msg = "x" * 1001
        response = client.post("/chat", json={"message": long_msg})
        assert response.status_code == 422

    def test_422_response_structure(self, client: TestClient):
        """Ответ 422 содержит detail."""
        response = client.post("/chat", json={"message": ""})
        data = response.json()
        assert "detail" in data


# ============================================================
# Сценарий 3: LLM error → fallback 200
# ============================================================

class TestLLMError:
    """Сценарий: ошибка LLM → fallback-ответ."""

    def test_llm_error_returns_200(self, failing_client: TestClient):
        """Ошибка LLM возвращает 200, а не 502."""
        response = failing_client.post("/chat", json={"message": "Привет"})
        assert response.status_code == 200

    def test_llm_error_returns_fallback(self, failing_client: TestClient):
        """В ответе fallback=True."""
        response = failing_client.post("/chat", json={"message": "Привет"})
        data = response.json()
        assert data["fallback"] is True
        assert "временно недоступен" in data["reply"].lower()

    def test_llm_error_not_cached(self, failing_client: TestClient):
        """Fallback не кэшируется — второй запрос тоже fallback."""
        resp1 = failing_client.post("/chat", json={"message": "Привет"})
        resp2 = failing_client.post("/chat", json={"message": "Привет"})
        assert resp1.json()["fallback"] is True
        assert resp2.json()["fallback"] is True


# ============================================================
# Сценарий 4: кэширование через API
# ============================================================

class TestAPICaching:
    """Сценарий: кэширование ответов через HTTP API."""

    def test_first_request_not_cached(self, client: TestClient):
        """Первый запрос не кэширован."""
        resp1 = client.post("/chat", json={"message": "Привет"})
        assert resp1.json()["cached"] is False

    def test_second_request_cached(self, client: TestClient):
        """Повторный запрос берётся из кеша."""
        client.post("/chat", json={"message": "Привет"})
        resp2 = client.post("/chat", json={"message": "Привет"})
        assert resp2.json()["cached"] is True

    def test_different_messages_not_cached(self, client: TestClient):
        """Разные сообщения не берутся из кеша."""
        client.post("/chat", json={"message": "Привет"})
        resp2 = client.post("/chat", json={"message": "Пока"})
        assert resp2.json()["cached"] is False

    def test_cache_persists_across_requests(self, client: TestClient):
        """Кеш работает между запросами (глобальный сервис)."""
        # Первый запрос — LLM
        resp1 = client.post("/chat", json={"message": "Тест"})
        assert resp1.json()["cached"] is False

        # Второй запрос — кеш
        resp2 = client.post("/chat", json={"message": "Тест"})
        assert resp2.json()["cached"] is True


# ============================================================
# Сценарий 5: восстановление после временного сбоя
# ============================================================

class TestRecovery:
    """Сценарий: восстановление модели после временного сбоя."""

    def test_recovery_after_failure(self):
        """Если LLM сначала падает, потом работает — кеш не заполняется."""
        cache = TTLCache(default_ttl=600)
        provider = MockLLMProvider(return_value="Ответ от LLM", fail_first_n=1)
        service = ChatService(
            llm_provider=provider,
            cache=cache,
            max_message_length=1000,
        )

        # Первый вызов — падение → fallback
        result1 = asyncio.run(service.chat("Привет"))
        assert result1.fallback is True
        assert result1.cached is False
        assert provider.call_count == 1

        # Второй вызов — успех → ответ кэшируется
        result2 = asyncio.run(service.chat("Привет"))
        assert result2.fallback is False
        assert result2.cached is False
        assert result2.reply == "Ответ от LLM"
        assert provider.call_count == 2

        # Третий вызов — из кеша
        result3 = asyncio.run(service.chat("Привет"))
        assert result3.cached is True
        assert result3.fallback is False
        assert provider.call_count == 2  # LLM больше не вызывается


# ============================================================
# Сценарий 6: edge cases
# ============================================================

class TestEdgeCases:
    """Граничные сценарии."""

    def test_long_message_accepted(self, client: TestClient):
        """Сообщение ровно 1000 символов принимается."""
        msg = "x" * 1000
        response = client.post("/chat", json={"message": msg})
        assert response.status_code == 200

    def test_unicode_message(self, client: TestClient):
        """Unicode-символы обрабатываются корректно."""
        response = client.post("/chat", json={"message": "Привет мир 🌍"})
        assert response.status_code == 200

    def test_special_chars_in_message(self, client: TestClient):
        """Специальные символы не ломают JSON."""
        response = client.post("/chat", json={"message": "Тест \"цитата\" и \n новая строка"})
        assert response.status_code == 200
