"""Prompt builder — формирует системный и пользовательский промпты."""

SYSTEM_PROMPT = (
    "Ты — полезный ассистент. Отвечай кратко и по делу на русском языке. "
    "Если вопрос неясен, уточни."
)


def build_messages(user_message: str) -> list[dict[str, str]]:
    """Сформировать список сообщений для LLM."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message},
    ]
