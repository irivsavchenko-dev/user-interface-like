"""API schemas для чат-эндпоинта."""

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(
        ...,
        description="Пользовательское сообщение",
        min_length=1,
        max_length=1000,
        examples=["Привет, как дела?"],
    )


class ChatResponse(BaseModel):
    reply: str = Field(
        ...,
        description="Ответ от LLM",
        examples=["Привет! У меня всё хорошо, спасибо!"],
    )
    cached: bool = Field(
        default=False,
        description="Взят ли ответ из кеша",
    )


class ErrorResponse(BaseModel):
    detail: str
