"""Chat API endpoint."""

import logging

from fastapi import APIRouter, Depends, Request

from api.schemas import ChatRequest, ChatResponse, ErrorResponse
from services.chat_service import ChatService, get_chat_service
from services.exceptions import AppError, LLMError, LLMParseError, ValidationError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])





@router.post("", response_model=ChatResponse, responses={422: {"model": ErrorResponse}})
async def chat(
    request: Request,
    service: ChatService = Depends(get_chat_service),
) -> ChatResponse:
    """Обработать пользовательский запрос через LLM.

    Принимает сообщение, обрабатывает через GigaChat и возвращает ответ.
    """
    body = await request.json()
    chat_req = ChatRequest(**body)
    try:
        return await service.chat(user_message=chat_req.message)
    except (ValidationError, AppError) as e:
        raise
    except LLMError as e:
        logger.error("LLM error: %s", e)
        raise
    except LLMParseError as e:
        logger.error("Parse error: %s", e)
        raise
    except Exception as e:
        logger.exception("Unexpected error in /chat")
        raise
