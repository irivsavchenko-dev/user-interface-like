from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(..., description="Пользовательское сообщение")


class ChatResponse(BaseModel):
    reply: str = Field(..., description="Ответ от LLM")
    cached: bool = Field(default=False, description="Взят ли ответ из кеша")
