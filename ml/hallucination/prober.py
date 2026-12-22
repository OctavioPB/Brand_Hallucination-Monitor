"""Ask AI assistants the prepared questions and verify every answer."""
from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

import httpx
import structlog

from ml.hallucination.claims import Verification, verify_answer
from ml.hallucination.prompts import ProbePrompt
from ml.llm.client import Completion, LLMClient, LLMError

logger = structlog.get_logger(__name__)

Mode = Literal["api", "search"]
_CONCURRENCY = 6
_MAX_ANSWER_TOKENS = 2048


@dataclass(frozen=True)
class ProbeTask:
    """One question to one model. ``search`` lets the model use web search."""

    prompt: ProbePrompt
    model: str
    mode: Mode = "api"


@dataclass(frozen=True)
class ProbeAnswer:
    task: ProbeTask
    completion: Completion
    verification: Verification

    @property
    def cost_usd(self) -> Decimal:
        """Answer plus verification."""
        return self.completion.cost_usd + self.verification.cost_usd


def plan_tasks(
    prompts: Sequence[ProbePrompt],
    models: Sequence[str],
    *,
    samples: int,
    search_models: Sequence[str] = (),
) -> list[ProbeTask]:
    """Order the work so that a budget stop trims repetitions, not whole questions.

    Web search costs far more per call, so it runs once, last, on core questions only.
    """
    tasks = [ProbeTask(p, m) for _ in range(samples) for p in prompts for m in models]
    core = [p for p in prompts if p.group == "core"]
    return tasks + [ProbeTask(p, m, "search") for p in core for m in search_models]


class BrandProber:
    def __init__(self, client: LLMClient, judge_model: str | None = None) -> None:
        self._client = client
        self._judge_model = judge_model

    def _run_one(self, task: ProbeTask) -> ProbeAnswer | None:
        try:
            completion = self._client.complete(
                task.model,
                task.prompt.text,
                max_tokens=_MAX_ANSWER_TOKENS,
                search=task.mode == "search",
            )
        except Exception as exc:
            # One failed question must not lose the rest of the scan. Log the type only for
            # HTTP errors: their message can carry the request URL.
            detail = (
                f"HTTP {exc.response.status_code}"
                if isinstance(exc, httpx.HTTPStatusError)
                else str(exc) if isinstance(exc, LLMError) else type(exc).__name__
            )
            logger.warning("Probe failed", model=task.model, prompt=task.prompt.key, error=detail)
            return None
        verification = verify_answer(
            completion.text,
            subject=task.prompt.subject,
            facts=task.prompt.facts,
            competitors=task.prompt.competitors,
            client=self._client,
            judge_model=self._judge_model,
        )
        return ProbeAnswer(task, completion, verification)

    def run(
        self, tasks: Sequence[ProbeTask], within_budget: Callable[[], bool]
    ) -> Iterator[list[ProbeAnswer]]:
        """Yield answers in small batches, checking the budget before each one.

        Spending can pass the limit by at most one batch.
        """
        with ThreadPoolExecutor(max_workers=_CONCURRENCY) as pool:
            for i in range(0, len(tasks), _CONCURRENCY):
                if not within_budget():
                    logger.warning("Budget reached, scan cut short", done=i, planned=len(tasks))
                    return
                batch = tasks[i : i + _CONCURRENCY]
                yield [a for a in pool.map(self._run_one, batch) if a is not None]
