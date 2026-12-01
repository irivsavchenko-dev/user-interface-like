"""Доменные исключения."""


class AppError(Exception):
    error_code: str = "INTERNAL_ERROR"
    http_status: int = 500

    def __init__(self, message: str, error_code: str | None = None):
        super().__init__(message)
        if error_code:
            self.error_code = error_code


class LLMError(AppError):
    error_code = "LLM_UNAVAILABLE"
    http_status = 502


class LLMTimeoutError(LLMError):
    error_code = "LLM_TIMEOUT"


class LLMRateLimitError(LLMError):
    error_code = "LLM_RATE_LIMIT"


class LLMParseError(AppError):
    error_code = "LLM_PARSE_ERROR"
    http_status = 502


class ValidationError(AppError):
    error_code = "VALIDATION_ERROR"
    http_status = 422
