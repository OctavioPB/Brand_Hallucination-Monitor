# hallucin8 · Brand Hallucination Monitor

> **Find out what AI assistants say about your brand, and get alerted when they get it wrong.**

[![CI](https://github.com/OctavioPB/Brand_Hallucination-Monitor/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/OctavioPB/Brand_Hallucination-Monitor/actions/workflows/ci.yml)
![Status: Prototype](https://img.shields.io/badge/status-Prototype-C8982A?style=flat-square)
![Python 3.12](https://img.shields.io/badge/Python%203.12-003366?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-003366?style=flat-square)
![Next.js 14](https://img.shields.io/badge/Next.js%2014-003366?style=flat-square)
![Qdrant](https://img.shields.io/badge/Qdrant-003366?style=flat-square)
![Neo4j](https://img.shields.io/badge/Neo4j-003366?style=flat-square)
![Celery](https://img.shields.io/badge/Celery-003366?style=flat-square)
![License: Proprietary](https://img.shields.io/badge/license-Proprietary-555555?style=flat-square)

hallucin8 asks leading AI models about your brand, compares the answers with facts you have verified, and tracks how your brand is perceived over time and against competitors.

## The problem

Customers now ask ChatGPT, Gemini or Claude for recommendations. Those models already hold an opinion about your brand, and it can be outdated, confused with a competitor, or simply false. Companies usually have no record of what is being said and no warning when it changes.

## What it does

| Feature | What it gives you |
|---|---|
| **Hallucination detection** | Flags false facts, competitor mix-ups and regulatory claims you must not make |
| **Brand manifest** | One place to define what is true about your brand. Every check is relative to it |
| **Error rates** | How often each AI model gets your brand wrong, with a margin of error |
| **Evidence and follow-up** | A tamper-evident file for each case, and a before-and-after check of your corrections |
| **Media association** | How strongly public mentions link the brand to reliability, innovation, pricing, leadership, compliance and support |
| **Competitor tracking** | Your media association scores next to those of competitors |
| **Alerts** | Webhook or email when a scan finds serious errors or a score passes your threshold |
| **Audit record** | A timestamped history for brand and compliance teams |

## How it works

```mermaid
flowchart LR
    A[Your verified<br/>brand facts] --> C[Compare]
    B[Answers from GPT<br/>Gemini and Claude] --> C
    C --> D[False claims<br/>flagged]
    C --> E[Error rate<br/>with margin]
    D --> F[Dashboard, alerts<br/>and reports]
    E --> F
```

Each question is asked several times, because AI answers vary. Media association is calculated separately, from public mentions. The methods are in [Architecture](docs/ARCHITECTURE.md).

## Quick start

You need Docker, Python 3.12+, Node.js 20+ and an OpenAI API key.

```powershell
git clone https://github.com/OctavioPB/Brand_Hallucination-Monitor.git
cd Brand_Hallucination-Monitor
.\demo.ps1       # Windows: starts everything and loads a demo company
```

On macOS and Linux, follow [Setup](docs/SETUP.md). The dashboard opens at `http://localhost:3000` with a fictional company, AcmeCorp.

## Built with

Python · FastAPI · Next.js · Celery · Redpanda (Kafka) · Apache Airflow · Qdrant · Neo4j · PostgreSQL · Redis

## Status and limits

- Prototype with demo data. It observes and reports; it does not change what AI models say.
- Results depend on the questions asked and the model version, and AI answers vary between runs.
- A SOC 2 [gap analysis](docs/security/soc2_gap_analysis.md) exists. It is a self-assessment, not a certification.

## Documentation

| Document | What you will find |
|---|---|
| [Setup](docs/SETUP.md) | Installation, demo data and optional services |
| [Dashboard guide](docs/USAGE.md) | What each page shows |
| [Architecture](docs/ARCHITECTURE.md) | Concepts, components and structure |
| [Security](docs/security/OVERVIEW.md) | Isolation, key handling and data deletion |
| [Development](docs/DEVELOPMENT.md) | Tests, linting and migrations |
| [Runbooks](docs/runbooks/on_call.md) | On-call procedures |

## License

Private. © 2026 OPB AI Mastery Lab. All rights reserved.

---

<div align="center">

**OPB** · *From Pipeline to Decision*

[Octavio Pérez Bravo](https://github.com/OctavioPB) · Data & AI Strategy Architect

</div>
