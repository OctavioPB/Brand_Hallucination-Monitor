"""BrandProber: failures, budget and verification of each answer."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock

from apps.api.models.brand import BrandManifest
from ml.hallucination.claims import RULES
from ml.hallucination.prober import BrandProber, plan_tasks
from ml.hallucination.prompts import build_prompts
from ml.llm.client import Completion, LLMClient, LLMError

PROMPTS = build_prompts("AcmeCorp", BrandManifest(regulatory_claims_to_avoid=["FDA approved"]))


def _client(answer: str = "AcmeCorp is FDA approved.") -> MagicMock:
    client = MagicMock(spec=LLMClient)
    client.supports.return_value = False
    client.complete.side_effect = lambda model, prompt, **_: Completion(
        model, model, answer, 10, 20, 5, Decimal("0.01")
    )
    return client


def test_answers_are_verified_against_their_own_subject() -> None:
    tasks = plan_tasks(PROMPTS, ["m"], samples=1)
    answers = [a for b in BrandProber(_client()).run(tasks, lambda: True) for a in b]
    assert len(answers) == len(tasks)
    for a in answers:
        assert a.verification.method == RULES
        assert any(f.is_error for f in a.verification.findings) != a.task.prompt.is_control


def test_one_failure_does_not_stop_the_scan() -> None:
    client = _client()
    ok = client.complete.side_effect
    calls = iter(range(1000))

    def flaky(model: str, prompt: str, **kwargs: object) -> Completion:
        if next(calls) == 0:
            raise LLMError("refused")
        return ok(model, prompt, **kwargs)

    client.complete.side_effect = flaky
    tasks = plan_tasks(PROMPTS, ["m"], samples=1)
    answers = [a for b in BrandProber(client).run(tasks, lambda: True) for a in b]
    assert len(answers) == len(tasks) - 1


def test_budget_is_checked_before_each_batch() -> None:
    client = _client()
    checks = iter([True, False])
    batches = list(
        BrandProber(client).run(plan_tasks(PROMPTS, ["m"], samples=5), lambda: next(checks))
    )
    assert len(batches) == 1
    assert client.complete.call_count == len(batches[0])


def test_search_mode_reaches_the_client() -> None:
    client = _client()
    tasks = plan_tasks(PROMPTS[:1], ["m"], samples=1, search_models=["m"])
    list(BrandProber(client).run(tasks, lambda: True))
    assert sorted(c.kwargs["search"] for c in client.complete.call_args_list) == [False, True]
