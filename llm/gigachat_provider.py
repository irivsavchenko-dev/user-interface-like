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
from llm.schemas import ChatRequest
from services.exceptions import LLMError, LLMParseError, LLMRateLimitError, LLMTimeoutError

logger = logging.getLogger(__name__)

# GigaChat API endpoints
GIGACHAT_API_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"
GIGACHAT_AUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
GIGACHAT_MODEL = "GigaChat"


class GigaChatProvider(BaseLLMProvider):
    """Провайдер GigaChat с retry-логикой и fallback."""

    model_name = "GigaChat"
    temperature = 0.7
    max_tokens = 2000

    def __init__(self, settings: Settings):
        self._app_id = settings.gigachat_client_id
        self._token = settings.gigachat_auth_key
        self._scope = settings.gigachat_scope
        self._timeout = settings.chat_timeout_seconds
        self._max_retries = settings.chat_max_retries
        self._verify_ssl = settings.verify_ssl
        self._client: httpx.AsyncClient | None = None
        self._access_token: str | None = None
        self._token_expires_at: float = 0

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------
    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=10.0, read=self._timeout, write=10.0, pool=10.0
                ),
                follow_redirects=True,
                verify=self._verify_ssl,
            )
        return self._client

    async def _get_access_token(self) -> str:
        """Получить/обновить access-токен GigaChat через Basic Auth."""
        if self._access_token and time.time() < self._token_expires_at:
            return self._access_token

        try:
            client = await self._ensure_client()
            headers = {
                "Authorization": f"Basic {self._token}",
                "RqUID": self._app_id,
                "Content-Type": "application/x-www-form-urlencoded",
            }
            data = {
                "scope": self._scope,
            }
            resp = await asyncio.wait_for(
                client.post(GIGACHAT_AUTH_URL, headers=headers, data=data),
                timeout=self._timeout,
            )
            resp.raise_for_status()
            result = resp.json()
            self._access_token = result["access_token"]
            # Token valid for 30 minutes, expire at 29 min
            self._token_expires_at = time.time() + 1740
            logger.info("[LLM API] Токен получен, expires in 29 min")
            return self._access_token
        except TimeoutError:
            raise LLMTimeoutError("Таймаут получения токена GigaChat") from None
        except httpx.HTTPStatusError as e:
            logger.error("Failed to get GigaChat token: %s", e.response.text)
            raise LLMError("Не удалось получить токен GigaChat") from e
        except Exception as e:
            logger.error("Token request failed: %s", e)
            raise LLMError("Не удалось получить токен GigaChat") from e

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
            "model": GIGACHAT_MODEL,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 2000,
        }

        last_error: Exception | None = None

        for attempt in range(1, self._max_retries + 1):
            logger.info("[LLM API] Запрос к GigaChat, попытка %d/%d", attempt, self._max_retries)
            try:
                response = await asyncio.wait_for(
                    client.post(GIGACHAT_API_URL, headers=headers, json=payload),
                    timeout=self._timeout,
                )

                if response.status_code == 429:
                    last_error = LLMRateLimitError("Превышен лимит запросов к GigaChat")
                    wait = min(2**attempt, 10)  # exponential backoff, max 10s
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
            except httpx.TimeoutException:
                last_error = LLMTimeoutError(
                    f"Таймаут вызова GigaChat (>{self._timeout}s)"
                )
                logger.warning("Timeout on attempt %d/%d", attempt, self._max_retries)
            except httpx.HTTPStatusError as e:
                last_error = LLMError(f"HTTP error {e.response.status_code}: {e.response.text}")
                logger.warning("HTTP error on attempt %d/%d: %s", attempt, self._max_retries, last_error)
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
    async def generate(self, request: ChatRequest) -> str:
        logger.info("[LLM] Запрос от пользователя: %s", request.message)
        messages = [
            {
                "role": "system",
                "content": "Ты — полезный ассистент. Отвечай кратко и по делу на русском языке.",
            },
            {"role": "user", "content": request.message},
        ]
        logger.debug("[LLM] Промпт: %s", messages)
        start_time = time.time()
        result = await self._call_api(messages)
        elapsed = time.time() - start_time
        logger.info("[LLM] Ответ получен за %.2fs, длина: %d символов", elapsed, len(result))
        return result

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None
