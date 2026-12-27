"""Правила запретов жанров: пользователь, настроение и профиль — ADR-051.

Модель передаёт только содержательные параметры, а `exclude_genres`
объединяется с `SessionState.context.genre_avoid`: снять запрет пользователя
модель не может (130 §4, п. 1). Лимит `MAX_EXCLUDE_GENRES` держит модуль данных
(data/130 §4.4), поэтому запреты сверх пятого в запрос не попадают.
"""

from __future__ import annotations

from .base import ToolRegistryBase, normalize_genre

# Пределы `exclude_genres` и `genres` — 130 §4.1, data/130 §4.4, ADR-051.
MAX_EXCLUDE_GENRES = 5
MAX_GENRE_WISHES = 5

# Профильный порог автоматического запрета — ADR-051.
PROFILE_BAN_THRESHOLD = -0.15

# Синонимы жанров: модель и человек называют жанр по-разному, а `find_movies`
# принимает только названия из справочника `get_genres()`. Ключи нормализованы
# (`normalize_genre`), значения — канонические названия справочника TMDB.
GENRE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "sci-fi": ("фантастика",),
    "sci fi": ("фантастика",),
    "сай-фай": ("фантастика",),
    "сай фай": ("фантастика",),
    "скай-фай": ("фантастика",),
    "скай фай": ("фантастика",),
    "научная фантастика": ("фантастика",),
    "фантастика": ("фантастика",),
    "хоррор": ("ужасы",),
    "ужасы": ("ужасы",),
    "мульт": ("мультфильм",),
    "мультик": ("мультфильм",),
    "анимация": ("мультфильм",),
    "мультфильм": ("мультфильм",),
    "ромком": ("мелодрама", "комедия"),
    "детектив": ("детектив",),
    "триллер": ("триллер",),
}

# Таблица «настроение → критерии», 125 §2, правило 6. Первая строка —
# запрещённые жанры, вторая — ограничение длительности; длительность
# применяется только при пустом `available_minutes` (ADR-051).
MOOD_CRITERIA: dict[str, tuple[tuple[str, ...], int | None]] = {
    "tired": (("триллер", "ужасы"), 100),
    "sad": (("ужасы", "боевик"), None),
    "calm": (("боевик", "триллер", "ужасы"), 120),
    "tense": (("триллер", "ужасы"), 120),
    "cheerful": ((), None),
    "other": (("боевик", "триллер", "ужасы"), 120),
}


class GenreRules(ToolRegistryBase):
    """Автоматические запреты и длительность по настроению — ADR-051."""

    def _remember_excluded(self, exclude: list[str] | None) -> None:
        """Запомнить жанры, исключённые при всех поисках хода.

        Хранится пересечение по успешным вызовам `find_movies`, а не
        объединение: выдача второго поиска не могла содержать только жанры,
        запрещённые первым, поэтому запрет, не ушедший в этот запрос, не
        должен отклонять его фильмы (120 §5, ADR-051). Запреты сверх лимита в
        запрос не попадают, значит, и отклонять законную выдачу не должны.
        """
        current = [name for name in exclude or []]
        if self.turn_state.excluded_genres is None:
            self.turn_state.excluded_genres = current
            return
        kept = {normalize_genre(name) for name in current}
        self.turn_state.excluded_genres = [
            name for name in self.turn_state.excluded_genres if normalize_genre(name) in kept
        ]

    def _automatic_excludes(self) -> list[tuple[str, float]]:
        """Автоматические запреты в порядке отбрасывания — ADR-051.

        Возвращаются пары «жанр, вес» по возрастанию веса: сначала профильные
        запреты с наименьшим |weight|, затем запреты настроения (их вес 0).
        Жанры из `genre_wishes` не запрещаются: явное пожелание сильнее правила.
        Повторы схлопываются — жанр может быть и в настроении, и в профиле.
        """
        wished = {normalize_genre(name) for name in self.context.genre_wishes or []}
        mood_bans, _runtime = MOOD_CRITERIA.get(self.turn_state.turn_mood or "", ((), None))
        profile_bans = [
            name
            for name, weight in self.profile.genre_weights.items()
            if weight <= PROFILE_BAN_THRESHOLD
        ]
        # Порядок отбрасывания: профильные по возрастанию |weight|, затем
        # запреты настроения (ADR-051).
        profile_bans.sort(key=lambda name: abs(self.profile.genre_weights[name]))

        result: list[tuple[str, float]] = []
        seen: set[str] = set()
        for name in [*profile_bans, *mood_bans]:
            key = normalize_genre(name)
            canonical = self._canonical.get(key)
            if canonical is None or key in wished or key in seen:
                continue
            seen.add(key)
            result.append((canonical, abs(self.profile.genre_weights.get(name, 0.0))))
        return result

    def _effective_runtime(self, requested: int | None) -> int | None:
        """Длительность: время пользователя жёстко, иначе — таблица настроения.

        Настроение действует, только если оно названо или выведено из сообщения
        текущего хода: `turn_mood` пуст для настроения из прошлых ходов
        (ADR-051). Ослабление критериев (120 §2.1) не трогает `max_runtime`,
        поэтому запрошенное моделью значение может только уменьшить ограничение.
        """
        if self.context.available_minutes is not None:
            return self.context.available_minutes
        _bans, mood_runtime = MOOD_CRITERIA.get(self.turn_state.turn_mood or "", ((), None))
        if mood_runtime is None:
            return requested
        if requested is None:
            return mood_runtime
        return min(requested, mood_runtime)

    def _canonical_genres(
        self, names: list[str] | None, *, limit: int | None = None
    ) -> tuple[list[str], list[str]]:
        """Привести названия к справочнику; вернуть найденные и неизвестные.

        Синонимы (`GENRE_SYNONYMS`) разворачиваются до канонических названий,
        «ромком» даёт два жанра. Неизвестное название не передаётся в модуль
        данных — иначе он ответил бы `UNKNOWN_GENRE`; вызывающий сообщает модели,
        каких названий нет в справочнике (125 §2, ADR-051).
        """
        found: list[str] = []
        missing: list[str] = []
        seen: set[str] = set()
        cap = MAX_GENRE_WISHES if limit is None else limit
        for raw in names or []:
            key = normalize_genre(raw)
            for target in GENRE_SYNONYMS.get(key, (key,)):
                canonical = self._canonical.get(normalize_genre(target))
                if canonical is None:
                    name = raw.strip() if target == key else target
                    if name and name not in missing:
                        missing.append(name)
                    continue
                normalized = normalize_genre(canonical)
                if normalized in seen or len(found) >= cap:
                    continue
                seen.add(normalized)
                found.append(canonical)
        return found, missing

    def _exclude_genres(self, requested: list[str] | None) -> list[str] | None:
        """Объединить `exclude_genres` модели с запретами пользователя и кода.

        Лимит `MAX_EXCLUDE_GENRES` — предел модуля данных (data/130 §4.4).
        Приоритет при переполнении: сначала `context.genre_avoid` (слова
        пользователя, сверх пятого отбрасываются), затем жанры модели, затем
        автоматические запреты профиля и настроения — они занимают только
        оставшиеся места (ADR-051). Неизвестные названия отбрасываются: в
        запрос уходят только жанры справочника.
        """
        merged: list[str] = []
        seen: set[str] = set()

        def add(name: str) -> None:
            canonical = self._canonical.get(normalize_genre(name), name)
            key = normalize_genre(canonical)
            if key not in seen:
                seen.add(key)
                merged.append(canonical)

        # Запреты пользователя — первыми: дубликаты схлопываются после
        # приведения к каноническому названию, лишние сверх пятого отбрасываются.
        user_bans, _unknown = self._canonical_genres(self.context.genre_avoid)
        for name in user_bans[:MAX_EXCLUDE_GENRES]:
            add(name)

        # Жанры модели — после пользовательских и только на оставшиеся места.
        model_bans, _unknown = self._canonical_genres(requested)
        for name in model_bans:
            if len(merged) >= MAX_EXCLUDE_GENRES:
                break
            add(name)

        # Автоматические запреты занимают только оставшиеся места. При
        # переполнении лимита первыми отбрасываются они (слабейший профильный,
        # затем запреты настроения), затем жанры модели, затем запреты
        # пользователя сверх пятого — они уже отрезаны выше.
        automatic = self._automatic_excludes()
        while len(merged) + len(automatic) > MAX_EXCLUDE_GENRES and automatic:
            automatic.pop(0)
        for name, _weight in automatic:
            add(name)
        return merged or None
