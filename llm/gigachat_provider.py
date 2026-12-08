"""GigaChat провайдер с retry, timeout и fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import httpx

from config.settings import Settings
from llm.base_provider import BaseLLMProvider
from services.exceptions import LLMError, LLMParseError, LLMRateLimitError, LLMTimeoutError

logger = logging.getLogger(__name__)

FALLBACK_REPLY = (
    "Сервис временно недоступен, попробуйте позже. "
    "Если проблема повторяется — свяжитесь с поддержкой."
)


class GigaChatProvider(BaseLLMProvider):
    """Провайдер GigaChat с retry-логикой и fallback."""

    def __init__(self, settings: Settings):
        self._app_id = settings.gigachat_client_id
        self._token = settings.gigachat_auth_key
        self._scope = settings.gigachat_scope
        self._api_url = settings.gigachat_api_url
        self._auth_url = settings.gigachat_auth_url
        self._model = settings.gigachat_model
        self._temperature = settings.temperature
        self._max_tokens = settings.max_tokens
        self._timeout = settings.chat_timeout_seconds
        self._max_retries = settings.chat_max_retries
        self._request_timeout = settings.request_timeout_seconds
        self._connect_timeout = settings.connect_timeout
        self._read_timeout = settings.read_timeout
        self._write_timeout = settings.write_timeout
        self._pool_timeout = settings.pool_timeout
        self._verify_ssl = settings.verify_ssl
        self._client: httpx.AsyncClient | None = None
        self._access_token: str | None = None
        self._token_expires_at: float = 0

    # ------------------------------------------------------------------
    # BaseLLMProvider properties
    # ------------------------------------------------------------------
    @property
    def model_name(self) -> str:
        return self._model

    @property
    def temperature(self) -> float:
        return self._temperature

    @property
    def max_tokens(self) -> int:
        return self._max_tokens

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------
    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=self._connect_timeout,
                    read=self._read_timeout,
                    write=self._write_timeout,
                    pool=self._pool_timeout,
                ),
                follow_redirects=True,
                verify=self._verify_ssl,
            )
        return self._client

    async def _get_access_token(self) -> str:
        """Получить/обновить access-токен GigaChat через Basic Auth с retry."""
        if self._access_token and time.time() < self._token_expires_at:
            return self._access_token

        last_error: Exception | None = None

        for attempt in range(1, self._max_retries + 1):
            try:
                client = await self._ensure_client()
                headers = {
                    "Authorization": f"Basic {self._token}",
                    "RqUID": self._app_id,
                    "Content-Type": "application/x-www-form-urlencoded",
                }
                data = {"scope": self._scope}

                resp = await asyncio.wait_for(
                    client.post(self._auth_url, headers=headers, data=data),
                    timeout=self._timeout,
                )
                resp.raise_for_status()
                result = resp.json()
                self._access_token = result["access_token"]
                self._token_expires_at = time.time() + 1740
                logger.info("[LLM API] Токен получен, expires in 29 min")
                return self._access_token

            except TimeoutError:
                last_error = LLMTimeoutError("Таймаут получения токена")
                logger.warning("Token timeout on attempt %d/%d", attempt, self._max_retries)
            except httpx.HTTPStatusError as e:
                # 4xx — постоянная ошибка, не повторяем
                logger.error(
                    "Token HTTP error: status=%d", e.response.status_code
                )
                raise LLMError("Не удалось получить токен GigaChat") from e
            except httpx.RequestError as e:
                last_error = LLMError("Ошибка подключения к GigaChat")
                logger.warning("Token request error on attempt %d/%d: %s", attempt, self._max_retries, e)
            except Exception as e:
                last_error = LLMError("Не удалось получить токен GigaChat")
                logger.warning("Token request failed on attempt %d/%d: %s", attempt, self._max_retries, e)

            if attempt < self._max_retries:
                wait = min(2**attempt, 10)
                logger.info("Retrying token in %ds...", wait)
                await asyncio.sleep(wait)

        raise last_error or LLMError("Не удалось получить токен GigaChat")

    # ------------------------------------------------------------------
    # API call
    # ------------------------------------------------------------------
    async def _call_api(self, messages: list[dict[str, str]]) -> str:
        """Вызвать GigaChat API с retry-логикой."""
        logger.info("[LLM API] Начало вызова GigaChat API")
        client = await self._ensure_client()
        token = await self._get_access_token()
        logger.debug("[LLM API] Токен получен")

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
        }

        last_error: Exception | None = None

        for attempt in range(1, self._max_retries + 1):
            logger.info("[LLM API] Запрос к GigaChat, попытка %d/%d", attempt, self._max_retries)
            try:
                response = await asyncio.wait_for(
                    client.post(self._api_url, headers=headers, json=payload),
                    timeout=self._timeout,
                )

                if response.status_code == 429:
                    last_error = LLMRateLimitError("Превышен лимит запросов к GigaChat")
                    # Не ждём после последней попытки
                    if attempt < self._max_retries:
                        wait = min(2**attempt, 10)
                        logger.warning("Rate limit hit, retrying in %ds", wait)
                        await asyncio.sleep(wait)
                    continue

                response.raise_for_status()
                result = response.json()
                choices = result.get("choices")
                if not choices:
                    raise LLMError("Ответ от GigaChat не содержит choices")
                content = choices[0].get("message", {}).get("content")
                if not content or not content.strip():
                    raise LLMError("Пустой ответ от GigaChat")
                logger.info("[LLM API] Ответ получен, статус: %d", response.status_code)
                return content.strip()

            except LLMRateLimitError:
                raise  # re-raise, already logged
            except LLMParseError:
                raise  # re-raise, already logged
            except TimeoutError:
                # asyncio.wait_for timeout
                last_error = LLMTimeoutError(
                    f"Таймаут вызова GigaChat (>{self._timeout}s)"
                )
                logger.warning("Timeout on attempt %d/%d", attempt, self._max_retries)
            except httpx.TimeoutException:
                last_error = LLMTimeoutError(
                    f"Таймаут вызова GigaChat (>{self._timeout}s)"
                )
                logger.warning("Timeout on attempt %d/%d", attempt, self._max_retries)
            except httpx.HTTPStatusError as e:
                status = e.response.status_code
                # 4xx — постоянные ошибки, не повторяем
                if 400 <= status < 500 and status not in (429,):
                    logger.error("Permanent HTTP error %d", status)
                    raise LLMError(f"HTTP error {status}") from e
                # 5xx — временные ошибки, повторяем
                last_error = LLMError(f"HTTP error {status}")
                logger.warning("HTTP error %d on attempt %d/%d", status, attempt, self._max_retries, last_error)
            except json.JSONDecodeError as e:
                last_error = LLMParseError(f"LLM вернул невалидный JSON: {e}")
                logger.warning("JSON parse error on attempt %d/%d: %s", attempt, self._max_retries, e)
            except KeyError as e:
                last_error = LLMParseError(f"Ответ от GigaChat не содержит ожидаемого поля: {e}")
                logger.warning("Missing key in response on attempt %d/%d: %s", attempt, self._max_retries, e)
            except LLMError as e:
                last_error = e
                logger.warning("LLM error on attempt %d/%d: %s", attempt, self._max_retries, e)
            except Exception as e:
                last_error = LLMError(f"Ошибка вызова GigaChat: {e}")
                logger.warning("Error on attempt %d/%d: %s", attempt, self._max_retries, e)

            if attempt < self._max_retries:
                wait = min(2**attempt, 10)
                logger.info("Retrying in %ds...", wait)
                await asyncio.sleep(wait)

        raise last_error or LLMError("Не удалось получить ответ от GigaChat")

    # ------------------------------------------------------------------
    # BaseLLMProvider interface
    # ------------------------------------------------------------------
    async def generate(self, messages: list[dict[str, str]]) -> str:
        logger.debug("[LLM] Промпт сформирован: %d messages", len(messages))
        start_time = time.time()

        try:
            result = await asyncio.wait_for(
                self._call_api(messages),
                timeout=self._request_timeout,
            )
            elapsed = time.time() - start_time
            logger.info("[LLM] Ответ получен за %.2fs, длина: %d символов", elapsed, len(result))
            return result
        except TimeoutError:
            logger.warning("Request timeout after %.2fs (budget: %ds)", time.time() - start_time, self._request_timeout)
            return FALLBACK_REPLY

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None
