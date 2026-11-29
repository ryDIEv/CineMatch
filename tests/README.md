# tests

Каталог для проверок по сценариям `TS-AG`, `TS-DB`, `TS-UI`. Сценарии — в `documents/testing/`.

- `fixtures/seed_movies.json` — 23 фильма для тестовой базы (ADR-042), включая пограничные случаи и косвенное внедрение в `overview`. В поставку и том данных не попадает.
- `fakes/fake_data.py` — `FakeDataModule`: заглушка модуля данных для тестов агента. Сигнатуры — по data/130 §3–4, данные в памяти, каждый вызов пишется в `calls`; фабрика `fake_user_with_ratings` готовит профиль под TS-AG-13 и TS-AG-14. Пересортировку по профилю и штраф за настроение заглушка не повторяет: это логика модуля данных (TS-DB).
- `interfaces/` — тесты API-слоя (ui/130): `stubs.py` — `StubData` и `StubOrchestrator` для `app.dependency_overrides`, `conftest.py` — приложение без lifespan и разбор SSE, `test_*.py` — по файлу на эндпоинт, `test_lifespan.py` — порядок старта (build.md §3), `run_stub_server.py` — стенд на заглушках (`uv run python tests/interfaces/run_stub_server.py --port 8000`).
- Подмена LLM и e2e-тесты добавляются по `documents/testing/ts-ag.md`; реальные вызовы RouterAI в unit-тестах запрещены.

Запуск после появления кода: `uv run pytest -q`.
