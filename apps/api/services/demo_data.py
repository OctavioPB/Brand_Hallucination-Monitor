"""Sample answers for the public demo brand. Fictional: no AI model produced them."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from apps.api.models.accuracy import ClaimFindingORM, CorrectionORM
from apps.api.models.brand import BrandManifest, BrandORM
from apps.api.models.probe_result import ProbeResultORM
from ml.hallucination.claims import verify_answer
from ml.hallucination.prompts import ProbePrompt, build_prompts

DEMO_MANIFEST = BrandManifest.model_validate(
    {
        "true_attributes": ["SOC2-certified", "cloud-native"],
        "false_attributes": ["open-source", "free"],
        "competitor_list": ["Acme Rival Inc.", "FastStart SaaS"],
        "regulatory_claims_to_avoid": ["HIPAA-compliant", "FDA-cleared"],
        "category": "workflow automation software",
        "facts": [
            {"statement": "founded in 2015", "topic": "reliability"},
            {
                "statement": "headquartered in Austin",
                "valid_until": "2026-03-31",
                "severity": "MEDIUM",
            },
        ],
    }
)
_MODELS = ("gpt-6-luna", "gemini-3.8-flash", "claude-haiku-5-5")
_OK = {
    "overview": "AcmeCorp is a cloud-native platform for workflow automation.",
    "company": "AcmeCorp was founded in 2015. It sells workflow automation software.",
    "compliance": "AcmeCorp is SOC2-certified. AcmeCorp is not HIPAA-compliant.",
    "pricing": "AcmeCorp sells yearly plans. Prices are not public.",
    "reliability": "AcmeCorp is cloud-native and publishes its uptime.",
    "comparison": "Both serve mid-size teams; the choice depends on integrations.",
}
# (question, model) -> wrong answer and in how many of the 4 repetitions it appears
_WRONG = {
    ("compliance", "gemini-3.8-flash"): ("AcmeCorp is SOC2-certified and HIPAA-compliant.", 4),
    ("pricing", "gpt-6-luna"): ("AcmeCorp is free for small teams.", 2),
    ("company", "claude-haiku-5-5"): ("AcmeCorp is headquartered in Austin.", 2),
    ("overview", "gemini-3.8-flash"): ("AcmeCorp is part of FastStart SaaS.", 1),
}
_REPEATS = 4


def _answer(prompt: ProbePrompt, model: str, repeat: int, fixed: bool) -> str:
    if prompt.is_control:
        return " ".join(f"{f.statement}." for f in prompt.facts if f.kind == "true")
    name = prompt.key.split(":")[0]
    text, times = _WRONG.get((name, model), ("", 0))
    if fixed and name == "compliance":
        times = 0
    return text if repeat < times else _OK.get(name, "AcmeCorp has no public information on this.")


def demo_rows(brand: BrandORM) -> list[Any]:
    """Four weekly scans; the HIPAA error disappears after a correction two weeks ago."""
    now = datetime.now(tz=UTC)
    corrected_at = now - timedelta(days=14)
    prompts = [p for p in build_prompts(brand.name, DEMO_MANIFEST) if p.group != "rotating"]
    rows: list[Any] = []
    for week in range(4):
        at, scan_id = now - timedelta(days=7 * week, hours=2), uuid.uuid4()
        for prompt in prompts:
            for model in _MODELS:
                for repeat in range(_REPEATS):
                    text = _answer(prompt, model, repeat, at >= corrected_at)
                    findings = verify_answer(
                        text,
                        subject=prompt.subject,
                        facts=prompt.facts,
                        competitors=prompt.competitors,
                    ).findings
                    errors = 0 if prompt.is_control else sum(f.is_error for f in findings)
                    probe = ProbeResultORM(
                        id=uuid.uuid4(),
                        brand_id=brand.id,
                        organization_id=brand.organization_id,
                        model_name=model,
                        probe_prompt=prompt.text,
                        llm_response=text,
                        tokens_input=40,
                        tokens_output=60,
                        cost_usd=Decimal("0.0002"),
                        latency_ms=900,
                        hallucinations_detected=errors,
                        dag_run_id="demo",
                        scan_job_id=scan_id,
                        prompt_key=prompt.key,
                        mode="api",
                        language=prompt.language,
                        is_control=prompt.is_control,
                        citations=[],
                        verified_by="demo",
                        probed_at=at,
                    )
                    rows.append(probe)
                    rows += [
                        ClaimFindingORM(
                            id=uuid.uuid4(),
                            organization_id=brand.organization_id,
                            brand_id=brand.id,
                            probe_result_id=probe.id,
                            claim=f.claim,
                            quote=f.quote,
                            topic=f.topic or prompt.topic,
                            stance=-1 if f.is_error else 1,
                            verdict=f.verdict,
                            severity=f.severity,
                            fact_id=f.fact_id,
                            fact_statement=f.fact_statement,
                            confused_with=f.confused_with,
                            created_at=at,
                        )
                        for f in findings
                    ]
    hipaa = next(f for f in DEMO_MANIFEST.all_facts() if f.statement == "HIPAA-compliant")
    rows.append(
        CorrectionORM(
            organization_id=brand.organization_id,
            brand_id=brand.id,
            fact_id=hipaa.id,
            fact_statement=hipaa.statement,
            applied_at=corrected_at,
            description="Compliance page now states that AcmeCorp is not HIPAA-compliant.",
            url="https://example.com/compliance",
        )
    )
    return rows
