"""Инструменты карточки и поиска по названию — agents/130 §4.5–4.6."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from cinematch.agents import trace as trace_builder
from cinematch.data.schemas import MovieDetails, MovieSummary
from cinematch.overall.errors import ToolError

from .base import ToolRegistryBase

type MovieId = Annotated[int, Field(description="Идентификатор фильма из каталога")]
type MovieTitle = Annotated[str, Field(description="Название фильма, как его назвал человек")]
type MovieYear = Annotated[int | None, Field(ge=1900, le=2030)]


class DetailTools(ToolRegistryBase):
    """Карточка фильма и поиск по названию."""

    def get_movie_with_credits(self, movie_id: MovieId) -> MovieDetails | dict[str, dict[str, str]]:
        """Карточка фильма с актёрами и описанием."""
        self.notify("get_movie_with_credits")
        try:
            details = self.data.get_movie_with_credits(movie_id)
        except ToolError as error:
            return self._error(error)
        self.record(
            trace_builder.trace_entry(
                "get_movie_with_credits",
                f"get_movie_with_credits(movie_id: {movie_id})",
                f"карточка «{details.title}»",
            )
        )
        return details

    def search_movie(
        self,
        title: MovieTitle,
        year: MovieYear = None,
    ) -> list[MovieSummary] | dict[str, dict[str, str]]:
        """Найти фильм по названию, не больше пяти совпадений."""
        self.notify("search_movie")
        try:
            found = self.data.search_movie(title, year)
        except ToolError as error:
            return self._error(error)
        self.record(
            trace_builder.trace_entry(
                "search_movie",
                f"search_movie(title: {title})",
                f"найдено {len(found)}",
            )
        )
        return found
