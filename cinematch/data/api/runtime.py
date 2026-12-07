"""Изменяемое состояние процесса: транспорты, паузы и кэш погоды.

Значения подменяются только в тестах (сеть и задержки): клиенты создаются с
этими значениями, в обычной работе они `None` и `time.sleep`. Кэш погоды живёт
в процессе — data/130 §8.4.
"""

from __future__ import annotations

import time

import httpx

from cinematch.data.clients.weather import WeatherClient

TMDB_TRANSPORT: httpx.BaseTransport | None = None
WEATHER_TRANSPORT: httpx.BaseTransport | None = None
SLEEP = time.sleep

# Клиент погоды создаётся при первом вызове и переживает вызовы (§8.4).
_weather_client: WeatherClient | None = None


def weather_client() -> WeatherClient:
    """Клиент Open-Meteo процесса; кэш переживает вызовы (data/130 §8.4)."""
    global _weather_client
    if _weather_client is None:
        _weather_client = WeatherClient(transport=WEATHER_TRANSPORT)
    return _weather_client
