"""Chat API endpoint."""

import logging

from fastapi import APIRouter

from api.schemas import ChatRequest, ChatResponse, ErrorResponse
from app_context import get_chat_service
from services.exceptions import AppError, LLMError, ValidationError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse, responses={422: {"model": ErrorResponse}})
async def chat(chat_req: ChatRequest) -> ChatResponse:
    """Обработать пользовательский запрос через LLM.

    Принимает сообщение, обрабатывает через GigaChat и возвращает ответ.
    """
    service = get_chat_service()
    try:
        return await service.chat(user_message=chat_req.message)
    except ValidationError as e:
        logger.warning("Validation error: code=%s", e.error_code)
        raise
    except LLMError as e:
        logger.error("LLM error: code=%s", e.error_code)
        raise
    except AppError as e:
        logger.error("App error: code=%s", e.error_code)
        raise
    except Exception:
        logger.exception("Unexpected error in /chat")
        raise
