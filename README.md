# GigaChat Chat API

Минимальный сервис: пользовательский запрос → LLM (GigaChat) → ответ.

## Возможности

- HTTP-эндпоинт для отправки сообщений
- Streamlit-интерфейс для генерации списков покупок
- Валидация входных данных
- Автоматическое обновление токена GigaChat (Basic Auth)
- Кэширование результатов (TTL 10 минут, max 1000 записей)
- Retry-логика с exponential backoff и классификацией ошибок
- Fallback-ответ при недоступности LLM (не кэшируется)
- Глобальные таймауты (connect/read/write/pool)
- Логирование в консоль и файл с request ID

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
2. Скопируй **Client ID** и **Auth Key**
3. Скопируй шаблон и заполни:

```cmd
copy .env.example .env
```

4. Отредактируй `.env`:

```env
GIGACHAT_CLIENT_ID=ТВОЙ_CLIENT_ID
GIGACHAT_AUTH_KEY=ТВОЙ_AUTH_KEY
GIGACHAT_SCOPE=GIGACHAT_API_PERS
```

Остальные настройки уже заполнены в `.env.example`:
- `GIGACHAT_API_URL` — endpoint GigaChat API
- `GIGACHAT_AUTH_URL` — endpoint для получения токена
- `GIGACHAT_MODEL` — модель (по умолчанию `GigaChat`)
- `VERIFY_SSL` — отключение SSL-верификации (по умолчанию `false`, для корпоративных прокси)

> Файл `.env` не должен попадать в репозиторий — он исключён в `.gitignore`.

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
  "cached": false,
  "fallback": false
}
```

**Response (200, из кеша):**
```json
{
  "reply": "Привет! У меня всё хорошо, спасибо!",
  "cached": true,
  "fallback": false
}
```

**Response (200, fallback):**
```json
{
  "reply": "Сервис временно недоступен, попробуйте позже. Если проблема повторяется — свяжитесь с поддержкой.",
  "cached": false,
  "fallback": true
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
pytest -v
```

## Логирование

Логи пишутся в:
- **Консоль** — INFO и выше
- **Файл** `logs/app.log` — DEBUG и выше (ротация по 5 МБ, 5 файлов)

Каждое сообщение содержит `request_id` (8 символов UUID) для трассировки запросов.

### Примеры логов

```
2026-12-09 14:30:00 [INFO] chat_service [a1b2c3d4]: [1/6] Запрос: len=45
2026-12-09 14:30:00 [INFO] chat_service [a1b2c3d4]: [2/6] Валидация пройдена: len=45
2026-12-09 14:30:00 [INFO] chat_service [a1b2c3d4]: [3/6] Cache MISS: len=45
2026-12-09 14:30:02 [INFO] gigachat_provider [a1b2c3d4]: [LLM API] Ответ получен, статус: 200
2026-12-09 14:30:02 [INFO] gigachat_provider [a1b2c3d4]: [LLM] Ответ получен за 1.52s, длина: 45 символов
```

## Структура проекта

```
├── .env.example           ← шаблон настроек (заполнить и скопировать как .env)
├── .gitignore             ← .env исключён из репозитория
├── api/
│   ├── chat.py          ← HTTP-эндпоинт
│   └── schemas.py       ← схемы запросов/ответов
├── config/
│   └── settings.py      ← настройки (pydantic-settings, читает .env)
├── llm/
│   ├── base_provider.py ← абстрактный интерфейс LLM
│   └── gigachat_provider.py ← провайдер GigaChat (retry, fallback)
├── services/
│   ├── chat_service.py  ← бизнес-логика
│   ├── exceptions.py    ← доменные исключения
│   └── prompt_builder.py ← формирование промпта
├── utils/
│   └── cache.py         ← TTL-кеш (max 1000 записей)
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
[4] GigaChat API (retry 3x, exponential backoff, timeout 60s)
    ↓
[5] Fallback при ошибке (не кэшируется)
    ↓
[6] Пост-обработка (очистка текста)
    ↓
[7] Запись в кэш (только успешные ответы)
    ↓
HTTP Response
```

## Retry-логика

При ошибках GigaChat выполняется до 3 попыток с exponential backoff:

| Код ошибки | Поведение |
|---|---|
| **4xx** (кроме 429) | Немедленный отказ, без повторов |
| **429** (Rate Limit) | Retry с задержкой 4s → 8s → 10s |
| **5xx** | Retry с задержкой 4s → 8s → 10s |
| **Timeout** | Retry с задержкой 4s → 8s → 10s |
| **Network error** | Retry с задержкой 4s → 8s → 10s |

### Глобальные таймауты

| Параметр | Значение по умолчанию | Назначение |
|---|---|---|
| `CONNECT_TIMEOUT` | 10s | Установка соединения |
| `READ_TIMEOUT` | 60s | Чтение ответа |
| `WRITE_TIMEOUT` | 10s | Отправка запроса |
| `POOL_TIMEOUT` | 10s | Ожидание в пуле |
| `CHAT_TIMEOUT_SECONDS` | 60s | Таймаут токена и API-вызова |
| `REQUEST_TIMEOUT_SECONDS` | 120s | Глобальный таймаут всего запроса |

## Кеширование

| Параметр | Значение | Описание |
|---|---|---|
| `CACHE_TTL` | 600 сек (10 мин) | Время жизни записи |
| `max_size` | 1000 | Максимум записей (LRU-эвристика) |
| Ключ | SHA256(message + model + temperature + system_prompt) | Уникальный хеш |
| Fallback | Не кэшируется | Резервные ответы не сохраняются |

## Зависимости

| Пакет | Назначение |
|---|---|
| `fastapi` | Веб-фреймворк |
| `uvicorn` | ASGI-сервер |
| `pydantic` | Валидация данных |
| `pydantic-settings` | Конфигурация из .env |
| `httpx` | HTTP-клиент |
| `streamlit` | Веб-интерфейс |
| `python-dotenv` | Загрузка .env |
| `pytest` | Тестирование |
| `pytest-asyncio` | Async-тесты |
| `ruff` | Линтер |
