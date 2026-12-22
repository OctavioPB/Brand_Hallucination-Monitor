# Development

> Technical reference for [hallucin8 · Brand Hallucination Monitor](../README.md).

## Development commands

```bash
# Run tests
pytest tests/ -v --cov=apps/api

# Lint + format (Python)
ruff check . && ruff format .

# Type check
mypy apps/api apps/workers

# Frontend lint
cd apps/dashboard && npm run lint

# New Alembic migration
cd apps/api && alembic revision --autogenerate -m "description"

# Load test (requires k6)
k6 run tests/k6/load_test.js
```
