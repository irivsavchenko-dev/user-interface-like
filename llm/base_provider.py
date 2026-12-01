from __future__ import annotations

from abc import ABC, abstractmethod

from llm.schemas import ChatRequest, ChatResponse


class BaseLLMProvider(ABC):
    """Абстрактный провайдер LLM."""

    @abstractmethod
    async def generate(self, request: ChatRequest) -> str:
        """Сгенерировать ответ на запрос. Выбрасывает LLMError при ошибке."""
        raise NotImplementedError
