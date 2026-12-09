"""Доменные исключения."""


class AppError(Exception):
    error_code: str = "INTERNAL_ERROR"
    http_status: int = 500

    def __init__(self, message: str, error_code: str | None = None):
        super().__init__(message)
        if error_code:
            self.error_code = error_code


class ValidationError(AppError):
    """Ошибка валидации входных данных."""

    error_code = "VALIDATION_ERROR"
    http_status = 422


class LLMError(AppError):
    """Ошибка взаимодействия с LLM (сеть, таймаут, серверный сбой)."""

    error_code = "LLM_UNAVAILABLE"
    http_status = 502


class LLMTimeoutError(LLMError):
    error_code = "LLM_TIMEOUT"


class LLMRateLimitError(LLMError):
    error_code = "LLM_RATE_LIMIT"


class LLMParseError(LLMError):
    """Ошибка разбора ответа LLM."""

    error_code = "LLM_PARSE_ERROR"
