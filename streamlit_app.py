"""Streamlit интерфейс для генерации списка покупок."""

import httpx
import streamlit as st
from pydantic_settings import BaseSettings, SettingsConfigDict


class StreamlitSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    streamlit_api_url: str = "http://localhost:8000/chat"


@st.cache_resource
def get_settings() -> StreamlitSettings:
    return StreamlitSettings()


def _decline_people(n: int) -> str:
    """Вернуть форму слова «человек» для числа n (1–10)."""
    mod10 = n % 10
    mod100 = n % 100
    if mod10 == 1 and mod100 != 11:
        return "человек"
    if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14:
        return "человека"
    return "человек"


def generate_shopping_list(dish: str, people: int, format_type: str) -> str:
    """Отправить запрос к FastAPI и получить ответ."""
    settings = get_settings()
    prompt = f"Сгенерируй список покупок для блюда: {dish} на {people} {_decline_people(people)}. Формат: {format_type}."
    try:
        resp = httpx.post(settings.streamlit_api_url, json={"message": prompt}, timeout=120)
        resp.raise_for_status()
        data = resp.json()
        return data["reply"]
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", "Неизвестная ошибка")
        except Exception:
            detail = e.response.text or "Неизвестная ошибка"
        return f"Ошибка сервера ({e.response.status_code}): {detail}"
    except httpx.ConnectError:
        return "Не удалось подключиться к серверу. Убедись, что FastAPI запущен (python main.py)."
    except Exception as e:
        return f"Ошибка: {e}"


st.set_page_config(page_title="Список покупок", page_icon="🛒", layout="wide")

st.title("🛒 Генератор списка покупок")
st.caption("Введи блюдо, выбери количество людей и формат — получи готовый список")

col1, col2 = st.columns([2, 1])

with col1:
    dish_input = st.text_area(
        "Блюдо / запрос",
        placeholder="Например: борщ с пампушками и салатам из свежих овощей",
        height=120,
    )

with col2:
    people_count = st.selectbox(
        "Количество людей",
        options=list(range(1, 11)),
        index=0,
    )
    format_type = st.selectbox(
        "Формат ответа",
        options=["список", "таблица", "с группировкой по категориям"],
        index=0,
    )

col_btn, _ = st.columns([1, 3])
with col_btn:
    generate_btn = st.button("🛍 Сгенерировать список покупок", type="primary", use_container_width=True)

st.divider()

if generate_btn:
    if not dish_input.strip():
        st.warning("Пожалуйста, введи блюдо или запрос.")
    else:
        with st.spinner("Генерирую список..."):
            result = generate_shopping_list(dish_input, people_count, format_type)

        st.subheader("Результат")
        st.markdown(result)
