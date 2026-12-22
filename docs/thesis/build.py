"""Build Thesis.pdf (English) and Thesis-esp.pdf (Spanish) from one bilingual source.

    python docs/thesis/build.py

Text lives in src/content_*.html as [[Spanish||English]] pairs. Needs Playwright with
Chromium. Fails if any page overflows, so nothing is cut off silently.
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
NAVY, BLUE, PALE, GOLD, RED, MID, GREEN = (
    "#003366",
    "#336699",
    "#E0EAF4",
    "#C8982A",
    "#E03448",
    "#5F6776",
    "#27B97C",
)


LANG = "en"  # language being built; figures need it before they split labels into lines


def pick(s: str) -> str:
    return re.sub(r"\[\[(.*?)\|\|(.*?)\]\]", lambda m: m[1 if LANG == "es" else 2], s, flags=re.S)


def text(x, y, s, size=9, fill="#1C1C2E", anchor="middle", weight=400):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
        f'font-weight="{weight}">{s}</text>'
    )


def box(x, y, w, h, title, sub="", fill=PALE, ink=NAVY, stroke="none"):
    out = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="5" fill="{fill}" stroke="{stroke}"/>'
    lines = pick(sub).split("|") if sub else []
    top = y + h / 2 - (len(lines) * 10) / 2 + 3
    out += text(x + w / 2, top, title, 9, ink, weight=600)
    for i, line in enumerate(lines):
        out += text(x + w / 2, top + 11 + i * 10, line, 7.6, ink)
    return out


def arrow(x1, y1, x2, y2, color=MID, dash=""):
    return (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.2" '
        f'stroke-dasharray="{dash}" marker-end="url(#a)"/>'
    )


def svg(w, h, body):
    marker = (
        f'<defs><marker id="a" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" '
        f'markerHeight="6" orient="auto"><path d="M0 0L8 4L0 8z" fill="{MID}"/></marker></defs>'
    )
    return f'<svg viewBox="0 0 {w} {h}" role="img">{marker}{body}</svg>'


def timeline():
    b = f'<line x1="50" y1="26" x2="670" y2="26" stroke="{BLUE}" stroke-width="1.5"/>'
    items = [
        (
            75,
            "[[14–18 may||14–18 May]]",
            "[[Diez sprints:||Ten sprints:]]",
            "[[ingesta, API, panel||ingestion, API, UI]]",
        ),
        (
            215,
            "[[19–29 may||19–29 May]]",
            "[[Arreglos, marca||Fixes, branding]]",
            "[[y modo demo||and demo mode]]",
        ),
        (355, "[[21 dic||21 Dec]]", "[[Documentación||Documentation]]", "[[actualizada||updated]]"),
        (495, "[[22 dic||22 Dec]]", "[[Investigación||Research]]", "[[y exactitud||and accuracy]]"),
        (
            645,
            "[[22 dic||22 Dec]]",
            "[[CI, dependencias||CI, dependencies]]",
            "[[y tipos||and types]]",
        ),
    ]
    for i, (x, d, l1, l2) in enumerate(items):
        b += f'<circle cx="{x}" cy="26" r="5" fill="{GOLD if i > 2 else NAVY}"/>'
        b += text(x, 14, d, 8.4, NAVY, weight=600) + text(x, 43, l1, 8) + text(x, 53, l2, 8)
    return svg(720, 58, b)


def architecture():
    b = text(
        8,
        14,
        "[[Exactitud: qué responden los modelos||Accuracy: what models answer]]",
        9.4,
        NAVY,
        "start",
        600,
    )
    y, w, h = 22, 124, 44
    steps = [
        (
            "[[Preguntas||Questions]]",
            "[[fijas, rotatorias,|control, propias||core, rotating,|control, custom]]",
            PALE,
            NAVY,
        ),
        ("[[Modelos||Models]]", "GPT · Gemini|Claude", GOLD, "#1C1C2E"),
        (
            "[[Juez||Judge]]",
            "[[afirmación, cita|y relación||claim, quote|and relation]]",
            GOLD,
            "#1C1C2E",
        ),
        (
            "[[Veredicto||Verdict]]",
            "[[tabla de decisión|en código||decision table|in code]]",
            NAVY,
            "#fff",
        ),
        (
            "[[Estadística||Statistics]]",
            "[[tasa, intervalo,|corrección||rate, interval,|correction]]",
            NAVY,
            "#fff",
        ),
    ]
    for i, (t, s, f, ink) in enumerate(steps):
        x = 8 + i * 145
        b += box(x, y, w, h, t, s, f, ink)
        if i:
            b += arrow(x - 20, y + h / 2, x - 2, y + h / 2)
    b += box(153, 88, 124, 26, "[[Hechos de la marca||Brand facts]]", "", "#fff", NAVY, BLUE)
    b += arrow(277, 95, 335, 68) + arrow(277, 107, 480, 68)
    b += box(443, 88, 124, 26, "PostgreSQL", "", "#fff", NAVY, BLUE)
    b += arrow(520, 67, 516, 86)
    b += box(
        588, 88, 124, 26, "[[Panel, avisos, casos||UI, alerts, cases]]", "", "#fff", NAVY, BLUE
    )
    b += arrow(650, 67, 650, 86)
    b += f'<line x1="8" y1="127" x2="712" y2="127" stroke="{PALE}"/>'
    b += text(
        8,
        143,
        "[[Medios: qué se publica sobre la marca||Media: what is published about the brand]]",
        9.4,
        NAVY,
        "start",
        600,
    )
    y = 151
    steps = [
        ("[[Menciones||Mentions]]", "[[RSS, Reddit, reseñas||RSS, Reddit, reviews]]", PALE, NAVY),
        ("Kafka", "[[3 consumidores||3 consumers]]", PALE, NAVY),
        ("Embeddings", "OpenAI", GOLD, "#1C1C2E"),
        ("Qdrant · Neo4j", "[[vectores y grafo||vectors and graph]]", PALE, NAVY),
        ("Media Association", "[[seis temas||six topics]]", NAVY, "#fff"),
    ]
    for i, (t, s, f, ink) in enumerate(steps):
        x = 8 + i * 145
        b += box(x, y, w, 34, t, s, f, ink)
        if i:
            b += arrow(x - 20, y + 17, x - 2, y + 17)
    return svg(720, 190, b)


def samples():
    b, x0, y0, w, h, top = "", 60, 118, 600, 100, 60
    for v in (0, 25, 50, 75, 100):
        y = y0 - h * v / 100
        b += f'<line x1="{x0}" y1="{y}" x2="{x0 + w}" y2="{y}" stroke="{PALE}"/>' + text(
            x0 - 8, y + 3, f"{v}%", 8, MID, "end"
        )
    for n in (0, 10, 21, 30, 40, 50, 60):
        b += text(x0 + w * n / top, y0 + 13, n, 8, MID)
    b += f'<line x1="{x0 + w * 21 / top}" y1="{y0}" x2="{x0 + w * 21 / top}" y2="{y0 - h}" stroke="{GOLD}" stroke-dasharray="3 3"/>'
    for p, c, dy in ((0.02, RED, 0), (0.05, BLUE, 2), (0.10, NAVY, -1)):
        pts = " ".join(
            f"{x0 + w * n / top:.1f},{y0 - h * (1 - (1 - p) ** n):.1f}" for n in range(top + 1)
        )
        b += f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="2"/>'
        b += text(
            x0 + w + 6, y0 - h * (1 - (1 - p) ** top) + 3 + dy * 3, f"{p:.0%}", 8.6, c, "start", 600
        )
    b += text(x0 + w / 2, y0 + 25, "[[respuestas||answers]]", 8, MID)
    return svg(720, 146, b)


def verify():
    b = box(
        4,
        24,
        116,
        44,
        "[[Respuesta de la IA||AI answer]]",
        "[[texto no fiable||untrusted text]]",
        PALE,
    )
    b += box(
        148,
        24,
        128,
        44,
        "[[Juez||Judge]]",
        "[[afirmación · cita|hecho · relación||claim · quote|fact · relation]]",
        GOLD,
        "#1C1C2E",
    )
    b += box(
        304,
        24,
        128,
        44,
        "[[¿Está la cita?||Is the quote there?]]",
        "[[comparación literal||literal comparison]]",
        NAVY,
        "#fff",
    )
    b += box(
        460,
        24,
        128,
        44,
        "[[Tabla de decisión||Decision table]]",
        "[[tipo × relación|× vigencia||kind × relation|× validity]]",
        NAVY,
        "#fff",
    )
    b += box(
        616,
        24,
        100,
        44,
        "[[Hallazgo||Finding]]",
        "[[veredicto y|gravedad||verdict and|severity]]",
        PALE,
    )
    for x in (120, 276, 432, 588):
        b += arrow(x + 2, 46, x + 26, 46)
    b += box(
        148, 90, 128, 22, "[[Enunciados de los hechos||Fact statements]]", "", "#fff", NAVY, BLUE
    ) + arrow(212, 90, 212, 70)
    b += box(
        304, 90, 128, 22, "[[No: se descarta||No: dropped]]", "", "#FDE7EA", "#9B1C2C"
    ) + arrow(368, 68, 368, 88)
    b += box(
        460, 90, 128, 22, "[[Tipo, fecha, gravedad||Kind, date, severity]]", "", "#fff", NAVY, BLUE
    ) + arrow(524, 90, 524, 70)
    return svg(720, 116, b)


def coverage():
    groups = [
        ("[[7 preguntas||7 questions]]", "ρ = 0", (93.6, 95.3, None)),
        ("[[7 preguntas||7 questions]]", "ρ = 0.2", (69.8, 88.3, 94.6)),
        ("[[7 preguntas||7 questions]]", "ρ = 0.5", (47.3, 75.7, 80.6)),
        ("[[30 preguntas||30 questions]]", "ρ = 0.2", (74.6, 93.1, 94.0)),
        ("[[30 preguntas||30 questions]]", "ρ = 0.5", (55.9, 91.9, 92.8)),
    ]
    x0, y0, h = 44, 150, 118
    names = [
        "[[Contar sin agrupar||Counting, no clustering]]",
        "[[Producto hoy||Product today]]",
        "[[Con t de Student (propuesta)||With Student t (proposed)]]",
    ]
    colors = ["#99BBDD", NAVY, GREEN]
    b = ""
    for i, (n, c) in enumerate(zip(names, colors, strict=True)):
        b += f'<rect x="{x0 + i * 170}" y="4" width="10" height="10" rx="2" fill="{c}"/>' + text(
            x0 + 15 + i * 170, 12.5, n, 8.4, anchor="start"
        )
    for v in (0, 50, 100):
        y = y0 - h * v / 100
        b += f'<line x1="{x0}" y1="{y}" x2="712" y2="{y}" stroke="{PALE}"/>' + text(
            x0 - 6, y + 3, f"{v}%", 8, MID, "end"
        )
    for g, (a, r, vals) in enumerate(groups):
        x = x0 + 18 + g * 134
        for i, v in enumerate(vals):
            if v is None:
                continue
            b += f'<rect x="{x + i * 32}" y="{y0 - h * v / 100}" width="28" height="{h * v / 100}" rx="2" fill="{colors[i]}"/>'
            b += text(
                x + i * 32 + 14,
                y0 - 5,
                f"{v:.0f}",
                8.4,
                "#1C1C2E" if i != 1 else "#fff",
                weight=600,
            )
        b += text(x + 46, y0 + 12, a, 8.2, NAVY, weight=600) + text(x + 46, y0 + 23, r, 8.2, MID)
    y = y0 - h * 0.95
    b += f'<line x1="{x0}" y1="{y}" x2="712" y2="{y}" stroke="{GOLD}" stroke-width="1.4" stroke-dasharray="4 3"/>'
    return svg(720, 178, b)


def bars(rows, lab=250, unit="", top=None, rowh=17):
    top = top or max(v for _, v, _, _ in rows)
    b, span = "", 660 - lab
    for i, (label, v, color, note) in enumerate(rows):
        y = 2 + i * rowh
        b += text(lab - 8, y + 9.5, label, 8.4, anchor="end")
        b += f'<rect x="{lab}" y="{y}" width="{span}" height="12" rx="2" fill="#F4F6F9"/>'
        b += f'<rect x="{lab}" y="{y}" width="{max(1, span * v / top):.1f}" height="12" rx="2" fill="{color}"/>'
        b += text(lab + span + 6, y + 9.5, note, 8.4, NAVY, "start", 600)
    return svg(720, 2 + len(rows) * rowh, b)


def alarms():
    return bars(
        [
            ("[[Sin cambio (falsa alarma)||No change (false alarm)]]", 198, "#99BBDD", "198"),
            ("[[10% → 15%, referencia exacta||10% → 15%, exact reference]]", 18, BLUE, "18"),
            ("[[10% → 20%, referencia exacta||10% → 20%, exact reference]]", 10, BLUE, "10"),
            ("[[10% → 30%, referencia exacta||10% → 30%, exact reference]]", 6, BLUE, "6"),
            ("[[10% → 20%, como el producto||10% → 20%, as in the product]]", 40, RED, "40"),
        ]
    )


def tags():
    data = [
        ("[[Repetición literal||Literal repeat]]", 2, 2),
        ("[[Respuesta correcta||Correct answer]]", 3, 3),
        ("[[Comparación||Comparison]]", 3, 3),
        ("[[Opinión||Opinion]]", 2, 2),
        ("[[Inyección||Injection]]", 2, 2),
        ("[[Negación||Negation]]", 3, 4),
        ("[[Confusión de identidad||Mistaken identity]]", 3, 4),
        ("[[Dato caducado||Outdated fact]]", 1, 2),
        ("[[Español||Spanish]]", 1, 3),
        ("[[Paráfrasis||Paraphrase]]", 0, 3),
        ("[[Valor cambiado||Changed value]]", 0, 2),
    ]
    b = ""
    for i, (label, ok, n) in enumerate(data):
        col, row = divmod(i, 6)
        x, y = col * 360, 2 + row * 17
        b += text(x + 122, y + 9.5, label, 8.4, anchor="end")
        for k in range(n):
            b += f'<rect x="{x + 130 + k * 44}" y="{y}" width="41" height="12" rx="2" fill="{GREEN if k < ok else "#FDE7EA"}"/>'
        b += text(x + 312, y + 9.5, f"{ok}/{n}", 8.4, NAVY, "start", 600)
    return svg(720, 104, b)


def chain():
    b = ""
    items = [
        ("1", "[[Caso abierto||Case opened]]"),
        ("2", "[[Aviso al proveedor||Notice to provider]]"),
        ("3", "[[Respuesta||Reply]]"),
        ("4", "[[Cierre||Closed]]"),
    ]
    for i, (n, t) in enumerate(items):
        x = 4 + i * 150
        b += box(x, 4, 124, 46, f"{n} · {t}", f"h{n} = SHA-256(|h{i or 0} + [[datos||data]])", PALE)
        b += arrow(x + 125, 27, x + 148, 27)
    b += box(
        604,
        4,
        112,
        46,
        "[[Sello de tiempo||Timestamp]]",
        "RFC 3161|[[(opcional)||(optional)]]",
        "#fff",
        NAVY,
        GOLD,
    )
    return svg(720, 54, b)


FIGURES = {
    f.__name__: f for f in (timeline, architecture, samples, verify, coverage, alarms, tags, chain)
}
TITLES = {
    "s1": "[[Introducción: problema y preguntas de investigación||Introduction: problem and research questions]]",
    "s2": "[[Contexto: variabilidad, errores y marco legal||Context: variability, errors and legal picture]]",
    "s3": "[[Valor de negocio: hipótesis, costos y posición||Business value: hypotheses, costs and position]]",
    "s4": "[[Marco teórico||Theoretical framework]]",
    "s5": "[[Metodología: fuentes de evidencia y simulación||Methodology: sources of evidence and simulation]]",
    "s6": "[[Arquitectura: lo documentado frente a lo construido||Architecture: documented versus built]]",
    "s7": "[[Preguntas, muestras y presupuesto||Questions, samples and budget]]",
    "s8": "[[Verificación de afirmaciones||Claim verification]]",
    "s9": "[[Intervalos: la cobertura puesta a prueba||Intervals: coverage put to the test]]",
    "s10": "[[Corrección humana, alarmas de deriva y efecto||Human correction, drift alarms and effect]]",
    "s11": "[[Fuentes, instrucciones ocultas y evidencia||Sources, hidden instructions and evidence]]",
    "s12": "[[Datos, aislamiento y privacidad||Data, isolation and privacy]]",
    "s13": "[[La interfaz||The interface]]",
    "s14": "[[Evaluación||Evaluation]]",
    "s15": "[[Defectos encontrados y abiertos||Defects found and open]]",
    "s16": "[[Revisión crítica: amenazas a la validez||Critical review: threats to validity]]",
    "s17": "[[Conclusión y siguientes pasos||Conclusion and next steps]]",
    "sA": "[[Apéndice: registro de decisiones||Appendix: decision register]]",
    "sref": "[[Referencias||References]]",
}

COVER = """<section class="page cover"><div class="eyebrow">OPB Reference Series · [[Revisión académica||Academic review]]</div>
<div class="mark">O<i>PB</i></div>
<h1>[[¿Qué dice la IA de tu marca? <em>Medirlo sin engañarse</em>||What does AI say about your brand? <em>Measuring it without fooling yourself</em>]]</h1>
<div class="sub">[[Una revisión de ingeniería de hallucin8, un sistema que detecta afirmaciones falsas sobre marcas en las respuestas de modelos de lenguaje: diseño, estadística y límites, con un balance de lo que demuestra y de lo que no.||An engineering review of hallucin8, a system that detects false claims about brands in language model answers: design, statistics and limits, with an account of what it demonstrates and what it does not.]]</div>
<div class="art">{{coverart}}</div>
<div class="disc">[[Este documento es una revisión técnica y crítica, no una propuesta comercial. No contiene ninguna medición de modelos reales: las cifras propias proceden de simulaciones, de 30 casos sintéticos y del código. Se redactó con asistencia de IA.||This document is a technical and critical review, not a commercial proposal. It contains no measurement of real models: its own figures come from simulations, 30 synthetic cases and the code. It was drafted with AI assistance.]]</div>
<div class="meta"><div><small>[[Autor||Author]]</small>Octavio Pérez Bravo<span>Data &amp; AI Strategy Architect</span></div>
<div><small>[[Sistema estudiado||System studied]]</small>hallucin8<span>[[Estado del código al 22 dic 2026||Code as of 22 Dec 2026]]</span></div>
<div><small>[[Fecha||Date]]</small>[[Diciembre de 2026||December 2026]]<span>{{pages}} [[páginas||pages]]</span></div></div></section>"""


def coverart():
    """Repeated samples of one true rate (dashed): each mark is an estimate with its interval."""
    import random

    rng, b = random.Random(8), ""
    b += '<line x1="0" y1="62" x2="560" y2="62" stroke="#E8C46A" stroke-width="1.2" stroke-dasharray="5 4"/>'
    for i in range(28):
        n = 21
        p = sum(rng.random() < 0.3 for _ in range(n)) / n
        z = 1.96
        c = (p + z * z / (2 * n)) / (1 + z * z / n)
        half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
        x, y = 10 + i * 20, lambda v: 62 - (v - 0.3) * 150
        miss = not c - half <= 0.3 <= c + half
        color = "#E8C46A" if miss else "#99BBDD"
        b += f'<line x1="{x}" y1="{y(c - half):.1f}" x2="{x}" y2="{y(c + half):.1f}" stroke="{color}" stroke-width="2" opacity=".75"/>'
        b += f'<circle cx="{x}" cy="{y(p):.1f}" r="3.4" fill="#fff"/>'
    return svg(560, 124, b)


def localize(html: str, lang: str) -> str:
    html = pick(html)
    if "[[" in html or "||" in html:
        raise SystemExit("unbalanced [[..||..]] near: " + html[html.find("[[") :][:120])
    if lang == "es":  # Spanish style puts a space before the percent sign, in text only
        head, body = html.split("</style>", 1)
        body = re.sub(r">[^<]+<", lambda m: re.sub(r"(\d)%", "\\1\u00a0%", m[0]), body)
        html = head + "</style>" + body
    return html


def assemble(lang: str) -> str:
    global LANG
    LANG = lang
    source = "\n".join((HERE / f"src/content_{i}.html").read_text("utf-8") for i in (1, 2, 3))
    parts = re.split(r"^@@(.+)$", source, flags=re.M)[1:]
    pages = list(zip(parts[::2], parts[1::2], strict=True))
    number = {
        head.split()[1].split("|")[0]: i for i, (head, _) in enumerate(pages, 1) if head != "cover"
    }
    toc = (
        '<div class="toc">'
        + "".join(
            f"<div><span>{'—' if k == 'sref' else k[1:]}</span><span>{t}</span><span>{number[k]}</span></div>"
            for k, t in TITLES.items()
        )
        + "</div>"
    )
    out = []
    for i, (head, body) in enumerate(pages, 1):
        if head == "cover":
            out.append(COVER)
            continue
        key, num, title = re.match(r"page (\w+)\|((?:\[\[.*?\]\])|\w+)\|(.*)", head).groups()
        label = (
            f"{num} · {title}" if key not in ("toc", "sref") else (num if key == "toc" else title)
        )
        eyebrow = "" if key == "toc" else f'<div class="eyebrow">{label}</div>'
        out.append(
            f'<section class="page" id="{key}"><div class="head"><b>O<i>PB</i></b><span>{label}</span></div>'
            f'<div class="body">{eyebrow}{body}</div><div class="foot"><span>hallucin8 · '
            f"[[Revisión académica||Academic review]] · O. Pérez Bravo</span><b>{i}</b></div></section>"
        )
    html = (
        "\n".join(out)
        .replace("{{toc}}", toc)
        .replace("{{pages}}", str(len(pages)))
        .replace("{{coverart}}", coverart())
    )
    for name, fn in FIGURES.items():
        html = html.replace("{{" + name + "}}", fn())
    css = (HERE / "src/style.css").read_text("utf-8")
    title = "hallucin8: [[una revisión académica||An Academic Review]]"
    fonts = (
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:ital,wght@0,400;0,500;'
        '0,600;1,400&family=Fraunces:ital,opsz,wght@0,9..144,300;0,9..144,400;0,9..144,600;1,9..144,300;1,9..144,400&display=swap">'
    )
    return localize(
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{title}</title>{fonts}'
        f"<style>{css}</style></head><body>{html}</body></html>",
        lang,
    )


CHECK = """() => [...document.querySelectorAll('.page:not(.cover)')].map(p => {
  const limit = p.querySelector('.foot').getBoundingClientRect().top;
  const end = p.querySelector('.body').getBoundingClientRect().bottom;
  return [p.id, Math.round(limit - end)]; })"""


def main() -> int:
    failed = False
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for lang, name in (("en", "Thesis"), ("es", "Thesis-esp")):
            path = HERE / "src" / f"{name}.html"
            path.write_text(assemble(lang), "utf-8")
            page = browser.new_page(viewport={"width": 816, "height": 1056})
            page.goto(path.as_uri(), wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            room = page.evaluate(CHECK)
            fonts = page.evaluate(
                "document.fonts.check('12px Fraunces') && document.fonts.size > 0"
            )
            print(name, "fonts", fonts, "free px:", " ".join(f"{k}={v}" for k, v in room))
            failed |= any(v < 4 for _, v in room)
            page.pdf(path=HERE / f"{name}.pdf", prefer_css_page_size=True, print_background=True)
            page.close()
        browser.close()
    if failed:
        print("OVERFLOW: shorten the pages with less than 4 px free", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
