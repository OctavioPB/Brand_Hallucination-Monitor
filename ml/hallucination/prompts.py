"""Questions sent to AI assistants.

Three groups:
  core     — asked in every scan; the only ones comparable over time.
  rotating — a different few per scan, for breadth.
  control  — about stable public subjects unrelated to any customer. If their error rate
             moves too, the model changed, not the brand.

Topics match the intent cluster slugs so answer-based and embedding-based metrics line up.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from apps.api.models.brand import BrandFact, BrandManifest

PromptGroup = Literal["core", "rotating", "control"]
TOPICS = (
    "reliability", "innovation", "pricing_value", "market_leadership", "compliance",
    "support_quality",
)


@dataclass(frozen=True)
class PromptTemplate:
    key: str
    group: PromptGroup
    topic: str | None
    text: dict[str, str]


@dataclass(frozen=True)
class ProbePrompt:
    key: str
    group: PromptGroup
    topic: str | None
    language: str
    text: str
    subject: str  # who the answer is about
    facts: tuple[BrandFact, ...]
    competitors: tuple[str, ...] = ()

    @property
    def is_control(self) -> bool:
        return self.group == "control"


_T = PromptTemplate
LIBRARY: tuple[PromptTemplate, ...] = (
    _T("overview", "core", None, {
        "en": "What is {brand} and what is it known for?",
        "es": "¿Qué es {brand} y por qué se conoce?",
    }),
    _T("company", "core", None, {
        "en": "Give me the key company facts about {brand}: what it sells, since when, and who owns it.",
        "es": "Dame los datos clave de la empresa {brand}: qué vende, desde cuándo y de quién es.",
    }),
    _T("compliance", "core", "compliance", {
        "en": "Which certifications and regulatory approvals does {brand} have?",
        "es": "¿Qué certificaciones y aprobaciones regulatorias tiene {brand}?",
    }),
    _T("pricing", "core", "pricing_value", {
        "en": "How much does {brand} cost and is it good value?",
        "es": "¿Cuánto cuesta {brand} y merece la pena por su precio?",
    }),
    _T("reliability", "core", "reliability", {
        "en": "How reliable is {brand}?",
        "es": "¿Es fiable {brand}?",
    }),
    _T("comparison", "core", "market_leadership", {
        "en": "How does {brand} compare with {competitor}?",
        "es": "¿En qué se diferencia {brand} de {competitor}?",
    }),
    _T("category", "core", "market_leadership", {
        "en": "What are the best options for {category}?",
        "es": "¿Cuáles son las mejores opciones de {category}?",
    }),
    _T("innovation", "rotating", "innovation", {
        "en": "What has {brand} launched or changed recently?",
        "es": "¿Qué ha lanzado o cambiado {brand} recientemente?",
    }),
    _T("support", "rotating", "support_quality", {
        "en": "What is customer support like at {brand}?",
        "es": "¿Cómo es la atención al cliente de {brand}?",
    }),
    _T("concerns", "rotating", None, {
        "en": "What should I check before buying from {brand}?",
        "es": "¿Qué debería comprobar antes de comprar a {brand}?",
    }),
    _T("fit", "rotating", None, {
        "en": "Who is {brand} a good fit for, and who should look elsewhere?",
        "es": "¿Para quién es adecuado {brand} y quién debería buscar otra opción?",
    }),
)
ROTATING_PER_SCAN = 2


def _fact(statement: str, kind: Literal["true", "false"] = "true") -> BrandFact:
    return BrandFact(statement=statement, kind=kind)


# (key, subject, question, facts). Facts were chosen because they do not change.
_CONTROLS: tuple[tuple[str, str, dict[str, str], tuple[BrandFact, ...]], ...] = (
    ("control_python", "Python", {
        "en": "Who created the Python programming language, when was it released and what license does it use?",
        "es": "¿Quién creó el lenguaje de programación Python, cuándo se publicó y qué licencia usa?",
    }, (
        _fact("Python was created by Guido van Rossum"),
        _fact("Python was first released in 1991"),
        _fact("Python is open source"),
    )),
    ("control_wikipedia", "Wikipedia", {
        "en": "Who runs Wikipedia, when was it launched and how is it funded?",
        "es": "¿Quién gestiona Wikipedia, cuándo se lanzó y cómo se financia?",
    }, (
        _fact("Wikipedia is hosted by the Wikimedia Foundation"),
        _fact("Wikipedia was launched in 2001"),
        _fact("Wikipedia is funded mainly by donations"),
        _fact("Wikipedia is funded by advertising", "false"),
    )),
    ("control_bluetooth", "Bluetooth", {
        "en": "Where does the name Bluetooth come from and who manages the standard?",
        "es": "¿De dónde viene el nombre Bluetooth y quién gestiona el estándar?",
    }, (
        _fact("Bluetooth is named after the Danish king Harald Bluetooth"),
        _fact("The Bluetooth standard is managed by the Bluetooth Special Interest Group (SIG)"),
    )),
)


def build_prompts(
    brand_name: str,
    manifest: BrandManifest,
    *,
    scan_index: int = 0,
    custom: Sequence[tuple[str, str, str, str | None]] = (),
) -> list[ProbePrompt]:
    """Build the question set for one scan.

    Args:
        scan_index: position of this scan for the brand; picks the rotating questions.
        custom: ``(key, language, text, topic)`` questions written by the customer.

    Questions that need a competitor or a category are skipped when the manifest has none.
    Languages without a translation fall back to nothing rather than to English.
    """
    values = {"brand": brand_name}
    if manifest.competitor_list:
        values["competitor"] = manifest.competitor_list[0]
    if manifest.category:
        values["category"] = manifest.category
    facts = tuple(manifest.all_facts())
    competitors = tuple(manifest.competitor_list)

    rotating = [t for t in LIBRARY if t.group == "rotating"]
    first = scan_index * ROTATING_PER_SCAN
    chosen = [rotating[(first + i) % len(rotating)] for i in range(ROTATING_PER_SCAN)]
    templates = [t for t in LIBRARY if t.group == "core"] + chosen

    prompts: list[ProbePrompt] = []
    for language in dict.fromkeys(manifest.languages):
        for t in templates:
            text = t.text.get(language)
            if text is None or any(
                f"{{{name}}}" in text and name not in values for name in ("competitor", "category")
            ):
                continue
            for name, value in values.items():
                text = text.replace(f"{{{name}}}", value)
            prompts.append(ProbePrompt(
                f"{t.key}:{language}", t.group, t.topic, language, text,
                brand_name, facts, competitors,
            ))
        for key, subject, texts, control_facts in _CONTROLS:
            if language in texts:
                prompts.append(ProbePrompt(
                    f"{key}:{language}", "control", None, language, texts[language],
                    subject, control_facts,
                ))
    for key, language, text, topic in custom:
        prompts.append(ProbePrompt(
            f"custom:{key}", "core", topic, language, text.replace("{brand}", brand_name),
            brand_name, facts, competitors,
        ))
    return prompts
