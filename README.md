# GigaChat Chat API

Минимальный сервис: пользовательский запрос → LLM (GigaChat) → ответ.

## Возможности

- HTTP-эндпоинт для отправки сообщений
- Streamlit-интерфейс для генерации списков покупок
- Валидация входных данных
- Автоматическое обновление токена GigaChat (Basic Auth)
- Кэширование результатов (TTL 10 минут)
- Fallback-ответ при недоступности LLM
- Логирование в консоль и файл

## Установка

### 1. Виртуальное окружение

```cmd
python -m venv .venv
.venv\Scripts\activate
```

### 2. Установка зависимостей

```cmd
pip install -r requirements.txt
```

### 3. Настройка GigaChat

1. Зайди на [developer.sber.ru](https://developer.sber.ru) → GigaChat API
2. Скопируй **Authorization key**
3. Вставь в `config/settings.py`:

```python
gigachat_auth_key: str = "СЮДА_ВСТАВИТЬ_КЛЮЧ"
```

Остальные настройки уже заполнены:
- `gigachat_client_id` — из личного кабинета
- `gigachat_scope` — `GIGACHAT_API_PERS`

## Запуск

### 1. Сервер (FastAPI)

```cmd
python main.py
```

Сервер запустится на `http://0.0.0.0:8000`

### 2. Веб-интерфейс (Streamlit)

```cmd
streamlit run streamlit_app.py
```

Интерфейс откроется на `http://localhost:8501`

Позволяет:
- Ввести название блюда
- Выбрать количество людей (1–10)
- Выбрать формат ответа (список, таблица, группировка по категориям)
- Сгенерировать список покупок через GigaChat

## API

### POST /chat

Отправить сообщение и получить ответ от LLM.

**Request:**
```json
{
  "message": "Привет, как дела?"
}
```

**Response (200):**
```json
{
  "reply": "Привет! У меня всё хорошо, спасибо!",
  "cached": false
}
```

**Response (422 — ошибка валидации):**
```json
{
  "detail": "Сообщение не может быть пустым",
  "error_code": "VALIDATION_ERROR"
}
```

**Response (502 — ошибка LLM):**
```json
{
  "detail": "Не удалось получить токен GigaChat",
  "error_code": "LLM_UNAVAILABLE"
}
```

### GET /health

Проверка работоспособности сервиса.

**Response (200):**
```json
{
  "status": "ok"
}
```

## Тесты

```cmd
pytest tests/test_chat.py -v
```

## Логирование

Логи пишутся в:
- **Консоль** — INFO и выше
- **Файл** `logs/app.log` — DEBUG и выше (ротация по 5 МБ)

### Примеры логов

```
2026-11-29 14:30:00 [INFO] chat_service: [1/6] Получен запрос: Привет
2026-11-29 14:30:00 [INFO] chat_service: [2/6] Валидация пройдена: Привет
2026-11-29 14:30:00 [INFO] chat_service: [3/6] Cache MISS: Привет
2026-11-29 14:30:02 [INFO] gigachat_provider: [LLM] Ответ получен за 1.52s, длина: 45 символов
```

## Структура проекта

```
llm-user-chat/
├── api/
│   ├── chat.py          ← HTTP-эндпоинт
│   └── schemas.py       ← схемы запросов/ответов
├── config/
│   └── settings.py      ← настройки приложения
├── llm/
│   ├── base_provider.py ← абстрактный интерфейс LLM
│   └── gigachat_provider.py ← провайдер GigaChat
├── services/
│   ├── chat_service.py  ← бизнес-логика
│   ├── exceptions.py    ← исключения
│   └── prompt_builder.py ← формирование промпта
├── utils/
│   └── cache.py         ← TTL-кеш
├── tests/
│   └── test_chat.py     ← тесты всех сценариев
├── main.py              ← FastAPI сервер
├── streamlit_app.py     ← Streamlit веб-интерфейс
└── requirements.txt     ← зависимости
```

## Pipeline обработки запроса

```
HTTP Request
    ↓
[1] Валидация (Pydantic + ChatService)
    ↓
[2] Кэш (TTLCache) — пропуск если есть
    ↓
[3] Prompt Builder (system + user messages)
    ↓
[4] GigaChat API (retry 3x, timeout 60s)
    ↓
[5] Пост-обработка (очистка текста)
    ↓
[6] Запись в кэш
    ↓
HTTP Response
```

## Зависимости

| Пакет | Назначение |
|---|---|
| `fastapi` | Веб-фреймворк |
| `uvicorn` | ASGI-сервер |
| `pydantic` | Валидация данных |
| `pydantic-settings` | Конфигурация |
| `httpx` | HTTP-клиент |
| `streamlit` | Веб-интерфейс |
| `python-dotenv` | .env файлы |
| `pytest` | Тестирование |
| `pytest-asyncio` | Async-тесты |
