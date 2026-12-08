"""TTL cache — кеш с временем жизни, ограничением размера и монотонным временем."""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass
from typing import Any


@dataclass
class _CacheEntry:
    value: Any
    expires_at: float


class TTLCache:
    """Кеш с TTL, ограничением размера и периодической очисткой."""

    def __init__(
        self,
        default_ttl: float = 300.0,
        max_size: int = 1000,
    ) -> None:
        self._default_ttl = default_ttl
        self._max_size = max_size
        self._store: dict[str, _CacheEntry] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            if time.monotonic() > entry.expires_at:
                del self._store[key]
                return None
            return entry.value

    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        ttl = ttl or self._default_ttl
        with self._lock:
            # Если ключ уже есть — обновляем
            if key in self._store:
                self._store[key] = _CacheEntry(
                    value=value,
                    expires_at=time.monotonic() + ttl,
                )
                return

            # Если кеш полон — удаляем самый старый (LRU-эвристика)
            if len(self._store) >= self._max_size:
                self._evict_one()

            self._store[key] = _CacheEntry(
                value=value,
                expires_at=time.monotonic() + ttl,
            )

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._store.pop(key, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def cleanup(self) -> int:
        """Удалить все просроченные записи. Возвращает количество удалённых."""
        now = time.monotonic()
        with self._lock:
            expired_keys = [
                k for k, v in self._store.items() if now > v.expires_at
            ]
            for k in expired_keys:
                del self._store[k]
            return len(expired_keys)

    def _evict_one(self) -> None:
        """Удалить первую запись (самую старую по вставке)."""
        if self._store:
            first_key = next(iter(self._store))
            del self._store[first_key]

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)

    @property
    def default_ttl(self) -> float:
        return self._default_ttl

    @default_ttl.setter
    def default_ttl(self, value: float) -> None:
        self._default_ttl = value


def make_cache_key(message: str, model: str, temperature: float, system_prompt: str) -> str:
    """Сформировать уникальный ключ кеша."""
    # SHA256 — детерминированный, фиксированная длина, учитывает все символы
    raw = f"{model}|{temperature}|{system_prompt}|{message}"
    return f"chat:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"
