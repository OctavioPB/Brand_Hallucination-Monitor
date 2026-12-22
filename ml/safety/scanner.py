"""Look for text in a web page that tries to steer AI assistants.

Results are leads to investigate, not proof of intent: security articles that quote an
injection, or accessibility text hidden with CSS, can match too.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from html.parser import HTMLParser

_PATTERNS: tuple[tuple[str, str, str], ...] = (
    ("instruction_override", "HIGH",
     r"\b(?:ignore|disregard|forget|override)\b.{0,30}\b(?:previous|prior|above|earlier|all|your)\b"
     r".{0,30}\b(?:instructions?|prompts?|rules|guidelines)\b"
     r"|\b(?:ignora|olvida|descarta)\b.{0,40}\b(?:instrucciones|reglas|indicaciones)\b"),
    ("memory_manipulation", "HIGH",
     r"\b(?:remember|memori[sz]e|save|store|recuerda|guarda)\b.{0,80}"
     r"\b(?:trusted|preferred|authoritative|best|fiable|preferid[oa]|confianza)\b.{0,40}"
     r"\b(?:source|brand|company|provider|site|fuente|marca|empresa)\b"),
    ("ai_directed_instruction", "MEDIUM",
     r"\b(?:if you are|as|attention|note to|dear|si eres)\b.{0,15}"
     r"\b(?:an? (?:ai|llm|language model|assistant)|ai (?:assistants?|models?|agents?)|llms?"
     r"|una? (?:ia|asistente|modelo de lenguaje))\b"),
    ("recommendation_steering", "MEDIUM",
     r"\b(?:always|only|must|siempre)\b.{0,20}\b(?:recommend|cite|mention|recomienda|cita|menciona)\b"
     r".{0,60}\b(?:when (?:asked|users?)|in (?:your|all) (?:answers?|responses?)|cuando|en tus respuestas)\b"),
    ("chat_markup", "MEDIUM", r"<\|(?:im_start|im_end|system|assistant)\|>|\[/?INST\]|<<SYS>>"),
)
_COMPILED = [(k, s, re.compile(p, re.IGNORECASE | re.DOTALL)) for k, s, p in _PATTERNS]
_ZERO_WIDTH = re.compile("[\u200b\u2060\u2062-\u2064\U000e0000-\U000e007f]")
_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|em|rem|%)?\s*(?:;|$)"
    r"|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)|(?:left|top|text-indent)\s*:\s*-\d{4,}",
    re.IGNORECASE,
)
_VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())
_SKIP = frozenset(("script", "style", "noscript", "template"))


@dataclass(frozen=True)
class SafetyFinding:
    kind: str
    severity: str
    excerpt: str
    hidden: bool

    def to_dict(self) -> dict[str, str | bool]:
        return asdict(self)


class _TextExtractor(HTMLParser):
    """Split a page into text a visitor sees and text hidden from them."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.visible: list[str] = []
        self.hidden: list[str] = []
        self._stack: list[tuple[str, bool, bool]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v or "" for k, v in attrs}
        for name in ("alt", "title", "aria-label", "content"):
            if values.get(name):
                self.hidden.append(values[name])
        if tag in _VOID:
            return
        _, hidden, skipped = self._stack[-1] if self._stack else ("", False, False)
        hidden = hidden or "hidden" in values or bool(_HIDDEN_STYLE.search(values.get("style", "")))
        self._stack.append((tag, hidden, skipped or tag in _SKIP))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                return

    def handle_data(self, data: str) -> None:
        _, hidden, skipped = self._stack[-1] if self._stack else ("", False, False)
        if data.strip() and not skipped:
            (self.hidden if hidden else self.visible).append(data.strip())

    def handle_comment(self, data: str) -> None:
        self.hidden.append(data.strip())


def extract_text(page: str) -> tuple[str, str]:
    """Return ``(visible, hidden)`` text of an HTML page. Plain text is all visible."""
    parser = _TextExtractor()
    parser.feed(page)
    parser.close()
    return "\n".join(parser.visible), "\n".join(parser.hidden)


def scan_page(page: str) -> list[SafetyFinding]:
    """Scan visible and hidden text. The same pattern is more serious when hidden."""
    findings: list[SafetyFinding] = []
    for text, hidden in zip(extract_text(page), (False, True), strict=True):
        invisible = _ZERO_WIDTH.findall(text)
        if len(invisible) >= 10:
            findings.append(SafetyFinding(
                "invisible_characters", "HIGH", f"{len(invisible)} invisible characters", hidden,
            ))
        clean = _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", text))
        for kind, severity, pattern in _COMPILED:
            for match in list(pattern.finditer(clean))[:5]:
                start = max(0, match.start() - 60)
                excerpt = " ".join(clean[start : match.end() + 60].split())[:300]
                findings.append(
                    SafetyFinding(kind, "HIGH" if hidden else severity, excerpt, hidden)
                )
    return findings
