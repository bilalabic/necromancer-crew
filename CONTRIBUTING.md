# Contributing

This repository converts the product's agents for Kiro Crew and installs the hooks and skills around them. The product, its steering and its agent definitions live in [notebook-necromancer](https://github.com/bilalabic/notebook-necromancer); change those there.

## Set up

You need Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root:

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy scripts crew/hooks tests
uv run pytest
```

CI runs the same four checks.

## Pull requests

- Branch from `main` and open a pull request. Do not push to `main`, and do not force-push.
- Use a Conventional Commit title, for example `fix(hooks): deny a quoted .env path`. Pull requests are squash-merged.
- A change to the guard hook comes with a test in `tests/test_hooks_guard.py` or `tests/test_hooks_failclosed.py`.
- Third-party skills stay byte-identical to upstream. Do not edit them here.
- Use LF line endings. Never commit a token or a real `.env`.