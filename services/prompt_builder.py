"""Prompt builder — формирует системный и пользовательский промпты."""

from config.settings import get_settings


def build_messages(user_message: str) -> list[dict[str, str]]:
    """Сформировать список сообщений для LLM."""
    settings = get_settings()
    return [
        {"role": "system", "content": settings.system_prompt},
        {"role": "user", "content": user_message},
    ]
