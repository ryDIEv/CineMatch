"""Сигнатуры заглушки против data/130 §3–4."""

from __future__ import annotations

import inspect

from tests.fakes.fake_data import (
    FakeDataModule,
)

# Сигнатуры из data/130 §3–4: имя → (параметры, значения по умолчанию).
# Порядок параметров и значения по умолчанию — часть контракта.
EXPECTED_SIGNATURES: dict[str, tuple[list[str], dict[str, object]]] = {
    "get_user_ratings": (["user_id", "limit"], {"limit": 20}),
    "get_user_profile": (["user_id"], {}),
    "get_weather": (["user_id"], {}),
    "find_movies": (
        [
            "user_id",
            "genres",
            "exclude_genres",
            "year_from",
            "year_to",
            "min_rating",
            "max_runtime",
            "exclude_ids",
            "mood",
            "limit",
        ],
        {
            "genres": None,
            "exclude_genres": None,
            "year_from": None,
            "year_to": None,
            "min_rating": None,
            "max_runtime": None,
            "exclude_ids": None,
            "mood": None,
            "limit": 15,
        },
    ),
    "get_movie_with_credits": (["movie_id"], {}),
    "search_movie": (["title", "year"], {"year": None}),
    "save_choice": (["user_id", "movie_id", "mood"], {"mood": None}),
    "save_rating": (
        ["user_id", "movie_id", "rating", "source", "mood_match"],
        {"mood_match": None},
    ),
    "close_choice": (["choice_id", "status"], {"status": "dismissed"}),
    "get_user": (["user_id"], {}),
    "save_consent": (["user_id", "source"], {}),
    "resolve_city": (["name"], {}),
    "save_user_settings": (["user_id", "city", "latitude", "longitude"], {}),
    "get_session_state": (["user_id"], {}),
    "save_session_state": (["user_id", "state"], {}),
    "clear_session_state": (["user_id"], {}),
    "get_pending_feedback": (["user_id"], {}),
    "get_history": (["user_id", "limit"], {"limit": 50}),
    "delete_user_data": (["user_id"], {}),
    "purge_expired": ([], {}),
    "ingest_movies": (
        ["pages", "from_year", "min_votes", "resume"],
        {"pages": 500, "from_year": 1970, "min_votes": 100, "resume": False},
    ),
    "get_catalog_size": ([], {}),
    "get_genres": ([], {}),
}
# Функции, у которых все параметры — только именованные (data/130 §4.4, §4.8).
KEYWORD_ONLY = {"find_movies", "save_rating"}


def test_signatures_match_data_contract() -> None:
    """Имена, порядок и значения по умолчанию совпадают с data/130 §3–4."""
    for name, (params, defaults) in EXPECTED_SIGNATURES.items():
        signature = inspect.signature(getattr(FakeDataModule, name))
        actual = [param for param in signature.parameters if param != "self"]
        assert actual == params, name
        for param_name, default in defaults.items():
            assert signature.parameters[param_name].default == default, (name, param_name)


def test_keyword_only_parameters() -> None:
    """`find_movies` и `save_rating` принимают все параметры только по имени."""
    for name in KEYWORD_ONLY:
        signature = inspect.signature(getattr(FakeDataModule, name))
        kinds = {param.kind for key, param in signature.parameters.items() if key != "self"}
        assert kinds == {inspect.Parameter.KEYWORD_ONLY}, name


def test_signatures_match_real_data_module() -> None:
    """Сигнатуры заглушки совпадают с настоящим `cinematch/data/api`.

    Сравниваются имена и порядок параметров, их вид, значения по умолчанию,
    аннотации параметров и типа возврата — то есть контракт data/130 §4.
    Классы возврата берутся из `cinematch/overall` и `cinematch/data/schemas.py`,
    поэтому структуры карточек и профиля тоже совпадают.
    """
    from cinematch.data import api as data_api

    # Каждая функция модуля данных есть в заглушке: ничего не забыто.
    assert set(EXPECTED_SIGNATURES) == set(data_api.__all__)

    for name in EXPECTED_SIGNATURES:
        fake_signature = inspect.signature(getattr(FakeDataModule, name))
        real_signature = inspect.signature(getattr(data_api, name))
        fake_params = {
            key: value for key, value in fake_signature.parameters.items() if key != "self"
        }
        real_params = real_signature.parameters
        assert list(fake_params) == list(real_params), name
        assert str(fake_signature.return_annotation) == str(real_signature.return_annotation), name
        for param_name, real in real_params.items():
            fake = fake_params[param_name]
            assert fake.kind is real.kind, (name, param_name)
            assert fake.default == real.default, (name, param_name)
            assert str(fake.annotation) == str(real.annotation), (name, param_name)


def test_functions_are_synchronous() -> None:
    """Функции модуля данных синхронные — ADR-047."""
    for name in EXPECTED_SIGNATURES:
        assert not inspect.iscoroutinefunction(getattr(FakeDataModule, name)), name
