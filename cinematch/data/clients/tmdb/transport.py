"""HTTP-клиент TMDB: темп, повторы и тайм-ауты — data/130 §7.1, §7.4.

Правила §7.4: не больше 40 запросов/с (пауза ≥ 25 мс), тайм-аут 10 с, ответ
429 — пауза из `Retry-After`, ответ 5xx или тайм-аут — ряд 1, 2, 4, 8, 16 с;
после пяти неудачных попыток загрузка останавливается. 404 на детали — `None`
(фильм пропускается), 401 — `IngestError` и остановка.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from cinematch.overall.logging import write_event

from .models import IngestError

BASE_URL = "https://api.themoviedb.org/3"
LANGUAGE = "ru-RU"
REQUEST_TIMEOUT_S = 10.0

# Темп: ≤ 40 запросов/с — пауза между запросами не меньше 25 мс (NFR-DB-05).
MIN_INTERVAL_S = 0.025

# Пять неудачных попыток на один запрос — загрузка останавливается (data/130 §7.4).
MAX_ATTEMPTS = 5
BACKOFF_S = (1, 2, 4, 8, 16)

# Маркер «404 разрешён»: `_get` возвращает None, а не повторяет запрос.
_STOP = object()


class TmdbClient:
    """Синхронный клиент TMDB с темпом и повторами (§7.4).

    `sleep` и `clock` подменяются в тестах: сеть и паузы не должны замедлять
    прогон. `transport` — `httpx.MockTransport` для ответов без сети.

    `TMDB_API_KEY` принимается в двух видах: ключ API v3 (32 символа) уходит
    параметром `api_key`, токен чтения v4 (JWT, начинается с `eyJ`) — заголовком
    `Authorization`. Иначе TMDB отвечает 401 на токен v4 в параметре.
    """

    def __init__(
        self,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = REQUEST_TIMEOUT_S,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._api_key = api_key
        # Токен чтения v4 — JWT: он передаётся заголовком, а не параметром (§7.1).
        self._bearer = api_key.strip().startswith("eyJ")
        self._sleep = sleep
        self._clock = clock
        self._last_request = float("-inf")
        self._client = httpx.Client(
            base_url=BASE_URL,
            timeout=timeout,
            headers={"Accept": "application/json"},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> TmdbClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # --- Запросы §7.1 ------------------------------------------------------

    def genre_list(self) -> list[dict[str, Any]]:
        """`GET /genre/movie/list` — справочник жанров целиком."""
        payload = self._get("/genre/movie/list", {"language": LANGUAGE})
        return list(payload.get("genres") or [])

    def discover_page(self, page: int, *, min_votes: int, from_year: int) -> list[dict[str, Any]]:
        """`GET /discover/movie` — до 20 фильмов страницы (§7.1, шаг 2)."""
        payload = self._get(
            "/discover/movie",
            {
                "language": LANGUAGE,
                "sort_by": "popularity.desc",
                "vote_count.gte": min_votes,
                "primary_release_date.gte": f"{from_year}-01-01",
                "include_adult": "false",
                "page": page,
            },
        )
        return list(payload.get("results") or [])

    def movie_details(self, tmdb_id: int) -> dict[str, Any] | None:
        """`GET /movie/{id}` с актёрами и сертификатами; 404 → `None` (§7.4)."""
        return self._get(
            f"/movie/{tmdb_id}",
            {"language": LANGUAGE, "append_to_response": "credits,release_dates"},
            allow_not_found=True,
        )

    # --- Темп и повторы ----------------------------------------------------

    def _pace(self) -> None:
        """Пауза до 25 мс с прошлого запроса: не больше 40 запросов/с."""
        now = self._clock()
        wait = MIN_INTERVAL_S - (now - self._last_request)
        if wait > 0:
            self._sleep(wait)
        self._last_request = self._clock()

    def _request(self, path: str, params: Mapping[str, object]) -> httpx.Response | None:
        """Один HTTP-запрос; сетевая ошибка — `None` и ряд повторов (§7.4)."""
        if self._bearer:
            request_params: dict[str, Any] = dict(params)
            request_headers = {"Authorization": f"Bearer {self._api_key.strip()}"}
        else:
            request_params = {**params, "api_key": self._api_key}
            request_headers = {}
        try:
            return self._client.get(path, params=request_params, headers=request_headers)
        except httpx.HTTPError:
            return None

    @staticmethod
    def _read(
        response: httpx.Response | None, *, allow_not_found: bool, path: str
    ) -> dict[str, Any] | object | None:
        """Разобрать ответ: словарь, `None` (повтор) или `_STOP` (404 разрешён)."""
        if response is None:
            return None
        if response.status_code == 200:
            try:
                payload = response.json()
            except ValueError:
                # Битый JSON — тот же ряд повторов, что и 5xx (§7.4).
                return None
            return payload if isinstance(payload, dict) else None
        if response.status_code == 401:
            write_event(
                "ingest_error",
                payload={"code": "TMDB_UNAUTHORIZED", "layer": "data"},
            )
            raise IngestError("unauthorized", "TMDB ответил 401: ключ не принят")
        if response.status_code == 404:
            if allow_not_found:
                return _STOP
            # Неописанный ответ: повторять бессмысленно, загрузка останавливается.
            raise IngestError("unavailable", "TMDB ответил 404 на запрос списка")
        return None

    def _get(
        self,
        path: str,
        params: Mapping[str, object],
        *,
        allow_not_found: bool = False,
    ) -> dict[str, Any] | None:
        """Запрос с повторами; 401 — `IngestError`, 404 — `None` при разрешении."""
        failure = 0
        while True:
            self._pace()
            response = self._request(path, params)
            payload = self._read(response, allow_not_found=allow_not_found, path=path)
            if payload is _STOP:
                return None
            if payload is not None:
                return payload

            delay = self._delay(response, failure, path)
            failure += 1
            if failure >= MAX_ATTEMPTS:
                raise IngestError(
                    "unavailable", f"TMDB не ответил на {path} после {MAX_ATTEMPTS} попыток"
                )
            self._sleep(delay)

    def _delay(self, response: httpx.Response | None, failure: int, path: str) -> float:
        """Пауза перед повтором; прочие ответы — остановка загрузки (§7.4)."""
        if response is not None and response.status_code == 429:
            # `Retry-After` — точная пауза; без него действует ряд повторов.
            return self._retry_after(response, failure)
        if response is None or response.status_code >= 500:
            return BACKOFF_S[min(failure, len(BACKOFF_S) - 1)]
        raise IngestError("unavailable", f"TMDB ответил {response.status_code} на {path}")

    @staticmethod
    def _retry_after(response: httpx.Response, failure: int = 0) -> float:
        """Пауза 429: секунды из `Retry-After`, иначе ряд повторов (§7.4)."""
        header = response.headers.get("Retry-After", "").strip()
        try:
            seconds = float(header)
        except ValueError:
            return BACKOFF_S[min(failure, len(BACKOFF_S) - 1)]
        return max(seconds, 0.0)
