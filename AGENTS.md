# AGENTS.md - dormouse-core

- Замороженный API: config, counters, errors, effect, coeffects, component, slot, order, plan, journal. Публичная поверхность записана в `api.txt` и сверяется CI-джобой `api-frozen` (`.github/workflows/ci.yml:93`, `tools/dump_api.py`).
- Любое изменение подписи - это новая версия пакета и перегенерация `api.txt` в том же коммите. `tests/test_api_freeze.py` не ослаблять.
- `core` не импортирует ничего из app, train или kernels: у пакета нет зависимостей (`pyproject.toml`). Разрешены stdlib и уже объявленные типы.
- Счётчики: флаг включён -> счётчик вырос; иначе `MissingReport` это провал, а не предупреждение (`src/dormouse_core/counters.py`).
- Ошибки типизированные: `LoudError`/`DormouseError` с `escape`. Голый `except` и тихая деградация запрещены.
- Один публичный класс на модуль, жёсткий потолок 400 строк (`tests/test_structure.py`); исключения это `*Error`, а не второй концепт.
- Команды (из `core/`):
  - `make install` = `pip install -e '.[dev]'`.
  - `make check` = ruff, format, mypy, pytest с покрытием, floor 92. Это ровно CI test-job.
  - `uv run pytest tests/test_invariants.py tests/test_api_freeze.py -q` - гейты инвариантов и API.
  - `python tools/dump_api.py > /tmp/api.txt && diff -u api.txt /tmp/api.txt` - локальная проверка `api-frozen`.
