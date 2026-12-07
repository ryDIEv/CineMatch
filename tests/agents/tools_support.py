"""Общие помощники тестов реестра инструментов."""

from __future__ import annotations

from cinematch.agents.tools import (
    ToolRegistry,
)
from cinematch.data.schemas import PreferenceProfile
from cinematch.overall.contracts import SessionState
from tests.fakes.fake_data import DEFAULT_USER_ID, FakeDataModule


def _registry(
    data: FakeDataModule,
    *,
    state: SessionState | None = None,
    profile: PreferenceProfile | None = None,
    progress: list[tuple[str, str]] | None = None,
) -> ToolRegistry:
    """Реестр хода; журнал прогресса — список, в который пишет обработчик."""
    collector = progress if progress is not None else []
    return ToolRegistry(
        data,
        user_id=DEFAULT_USER_ID,
        state=state or SessionState(stage="dialog"),
        profile=profile,
        on_progress=lambda step, text: collector.append((step, text)),
    )


def _profile(**weights: float) -> PreferenceProfile:
    """Профиль с заданными весами жанров и без весов актёров."""
    return PreferenceProfile(genre_weights=dict(weights), actor_weights={}, ratings_count=4)
