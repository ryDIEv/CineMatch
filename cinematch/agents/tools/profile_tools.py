"""Инструменты чтения профиля, оценок и погоды — agents/130 §4.1–4.3."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from cinematch.agents import trace as trace_builder
from cinematch.data.schemas import PreferenceProfile, RatedMovie, Weather
from cinematch.overall.errors import ToolError

from .base import ToolRegistryBase

type RatingsLimit = Annotated[int, Field(ge=1, le=50, description="Сколько оценок вернуть")]


class ProfileTools(ToolRegistryBase):
    """Оценки, профиль вкуса и погода — данные только читаются."""

    def get_user_ratings(
        self,
        limit: RatingsLimit = 20,
    ) -> list[RatedMovie] | dict[str, dict[str, str]]:
        """Последние оценки пользователя: что смотрел и как оценил."""
        self.notify("get_user_ratings")
        try:
            ratings = self.data.get_user_ratings(self.user_id, limit)
        except ToolError as error:
            return self._error(error)
        self.record(
            trace_builder.trace_entry(
                "get_user_ratings",
                f"get_user_ratings(limit: {limit})",
                f"оценок: {len(ratings)}",
            )
        )
        return ratings

    def get_user_profile(self) -> PreferenceProfile:
        """Веса жанров и актёров из оценок пользователя.

        Вызывай, только если человек спрашивает о своём вкусе; для подборки
        профиль уже подставлен в промпт.
        """
        self.notify("get_user_profile")
        profile = self.data.get_user_profile(self.user_id)
        self.record(
            trace_builder.trace_entry(
                "get_user_profile",
                "get_user_profile()",
                f"оценок: {profile.ratings_count}, жанров: {len(profile.genre_weights)}",
            )
        )
        return profile

    def get_weather(self) -> Weather | None:
        """Погода в городе пользователя; null — данных нет, тогда погоду не упоминай."""
        self.notify("get_weather")
        weather = self.data.get_weather(self.user_id)
        self.record(
            trace_builder.trace_entry(
                "get_weather", "get_weather()", trace_builder.weather_summary(weather)
            )
        )
        return weather
