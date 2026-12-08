"""FastAPI application — минимальный чат-сервис с GigaChat."""

import contextvars
import logging
import logging.handlers
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.chat import router as chat_router
from app_context import init_components, shutdown_components
from config.settings import get_settings
from services.exceptions import AppError, LLMError

# Context var для request ID
_request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default=""
)


def setup_logging() -> None:
    """Настроить логирование: файл + консоль. Импотентна — не дублирует обработчики."""
    root_logger = logging.getLogger()

    # Защита от повторной инициализации
    if root_logger.handlers:
        return

    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)

    log_format = "%(asctime)s [%(levelname)s] %(name)s [%(request_id)s]: %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"

    class RequestIDFilter(logging.Filter):
        """Добавляет request_id к каждому сообщению."""

        def filter(self, record: logging.LogRecord) -> bool:
            record.request_id = _request_id_var.get() or "-"
            return True

    # Консоль — INFO и выше
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(logging.Formatter(log_format, datefmt=date_format))
    console_handler.addFilter(RequestIDFilter())

    # Файл — DEBUG и выше, ротация по 5 МБ, 5 файлов
    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / "app.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(log_format, datefmt=date_format))
    file_handler.addFilter(RequestIDFilter())

    root_logger.setLevel(logging.DEBUG)
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    # Тихий httpx — только ошибки
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Инициализация и очистка долгоживущих компонентов."""
    init_components()
    logging.info("Components initialized: cache (TTL=%ds, max=%d), LLM provider", 600, 1000)

    yield

    await shutdown_components()
    logging.info("Application shutdown complete")


app = FastAPI(
    title="GigaChat Chat API",
    description="Минимальный сервис: пользовательский запрос -> LLM -> ответ",
    version="1.0.0",
    lifespan=lifespan,
)


# ---- Middleware ----


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """Добавляет уникальный ID к каждому запросу."""
    request_id = str(uuid.uuid4())[:8]
    _request_id_var.set(request_id)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- Exception handlers ----


@app.exception_handler(AppError)
async def app_error_handler(request, exc: AppError):  # type: ignore[reportUnknownParameterType]
    return JSONResponse(
        status_code=exc.http_status,
        content={"detail": str(exc), "error_code": exc.error_code},
    )


@app.exception_handler(LLMError)
async def llm_error_handler(request, exc: LLMError):  # type: ignore[reportUnknownParameterType]
    return JSONResponse(
        status_code=exc.http_status,
        content={"detail": str(exc), "error_code": exc.error_code},
    )


# ---- Routers ----

app.include_router(chat_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# ---- Settings (for reference) ----

setup_logging()

settings = get_settings()
logging.info(
    "Settings loaded: host=%s, port=%d, max_message_length=%d",
    settings.host,
    settings.port,
    settings.max_message_length,
)

# ---- Запуск ----

if __name__ == "__main__":
    import uvicorn

    # Инициализация компонентов перед запуском сервера
    init_components()

    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )
