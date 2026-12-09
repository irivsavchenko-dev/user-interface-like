from __future__ import annotations

from abc import ABC, abstractmethod


class BaseLLMProvider(ABC):
    """Абстрактный провайдер LLM."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Имя модели, используемое для кэширования."""
        raise NotImplementedError

    @property
    @abstractmethod
    def temperature(self) -> float:
        """Температура генерации."""
        raise NotImplementedError

    @property
    @abstractmethod
    def max_tokens(self) -> int:
        """Максимальное количество токенов в ответе."""
        raise NotImplementedError

    @abstractmethod
    async def generate(self, messages: list[dict[str, str]]) -> str:
        """Сгенерировать ответ на список сообщений. Выбрасывает LLMError при ошибке."""
        raise NotImplementedError
