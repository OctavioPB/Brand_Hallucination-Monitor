"""Regression tests for runtime bugs that mypy found in the embedding code."""

from unittest.mock import MagicMock, patch

import pytest
from qdrant_client import QdrantClient

from apps.api.services.cost_guard import CostGuard
from ml.embeddings.qdrant_store import QdrantStore
from ml.embeddings.service import EmbeddingService


def test_ensure_collections_creates_them():
    store = QdrantStore(url="http://localhost:1")
    store._client = QdrantClient(":memory:")
    store.ensure_collections()
    store.ensure_collections()  # a second run must not fail
    assert len(store._client.get_collections().collections) == 3


def test_embedding_checks_the_budget_with_an_estimate():
    class Stop(Exception):
        pass

    redis = MagicMock()
    redis.get.return_value = None
    redis.mget.return_value = [None]
    guard = MagicMock()
    guard.check_budget.side_effect = Stop
    service = EmbeddingService(api_key="k", redis_client=redis, cost_guard=guard, org_id="org")
    with pytest.raises(Stop):
        service.embed_batch([("id", "a" * 4_000_000)], dag_run_id="run", job_type="test")
    org, cost = guard.check_budget.call_args.args
    assert org == "org"
    assert cost == pytest.approx(0.02)  # 1M tokens


def test_budget_check_lets_calls_through_when_the_db_is_down():
    with patch("psycopg2.connect", side_effect=OSError("down")):
        CostGuard("postgresql://x", max_daily_spend_usd=1.0).check_budget("org", 0.5)
