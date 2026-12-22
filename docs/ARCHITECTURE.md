# Architecture

> Technical reference for [hallucin8 · Brand Hallucination Monitor](../README.md).

## Architecture

```
External sources (mentions, reviews)        LLM Probe Engine (GPT · Gemini · Claude)
            │                                           │
            ▼                                           ▼
     Kafka Topics ──────────────► Celery Workers ──► OpenAI Embeddings (text-embedding-3-small)
                                        │                       │
                                        │                       ▼
                                        │              Qdrant  (vector store · 1536-dim)
                                        │              Neo4j   (knowledge graph)
                                        └────────────► PostgreSQL (metadata · orgs · jobs)
                                                       Redis   (cache · queues · rate limits)
                                                            │
                                                            ▼
                                                  FastAPI REST / SSE
                                                            │
                                             ┌──────────────┼──────────────┐
                                             ▼              ▼              ▼
                                     Next.js Dashboard  Webhooks       Alert emails
```

### Core concepts

**Answer accuracy** — the main metric: the share of AI answers that contain at least one claim contradicting the brand's facts, with a 95% interval. See [Answer accuracy](#answer-accuracy).

**Semantic Proximity Score (SPS)** — how close public mentions of the brand sit to a topic description in the embedding space of `text-embedding-3-small`. The dashboard calls it **Media Association**. It describes media coverage, not what AI models answer, and it is not computed per LLM.

```
SPS(b, c) = (cos(b, c) + 1) / 2    b, c ∈ ℝ¹⁵³⁶
```

Unrelated text therefore scores about 0.50, not 0.

**Brand Hallucination** — when a probed LLM associates a brand with false attributes, conflates it with a competitor, or outputs a regulatory claim that must not be attributed to the brand. Detected against the brand manifest.

**Brand Manifest** — the ground truth each org defines: `true_attributes`, `false_attributes`, `competitor_list`, `regulatory_claims_to_avoid`. All hallucination detection is relative to this manifest.

**Intent Clusters** — six pre-defined semantic buckets used as scoring dimensions: `reliability · innovation · pricing_value · market_leadership · compliance · support_quality`.

## Answer accuracy

```mermaid
flowchart LR
    A[Scan job] --> B[Ask each model<br/>several times]
    B --> C[Extract claims and<br/>compare with facts]
    C --> D[(claim_findings)]
    D --> E[Rates and<br/>intervals]
    D --> F[Alerts]
    D --> G[Cases and<br/>evidence files]
```

1. `POST /api/v1/scan-jobs` or the probing DAG creates a job. **A Celery worker must be running** to process it: `celery -A apps.workers.celery_app worker`.
2. The prober asks built-in, custom and unrelated control questions, `PROBE_SAMPLES` times each. It stops when the organization reaches `MAX_DAILY_PROBE_COST_USD`.
3. The judge model reports how each claim relates to each fact. Code, not the model, derives the verdict and severity. A claim with no matching fact is *unverified*, never false.
4. If the judge is unavailable or `JUDGE_MODEL=none`, keyword rules are used. They miss many errors ([measured results](research.md#implementation-status)).

| Behaviour | Detail |
|---|---|
| Older probe results | They have no `verified_by` value and are left out of the rates |
| Intervals | Wilson intervals, widened because answers to one question resemble each other |
| Correction for judge errors | Applied per model after 20 flagged and 20 other claims are reviewed by a person |
| Evidence files | SHA-256 hash chain. An external RFC 3161 timestamp is added only if `TSA_URL` is set |
| Page checks | Only public addresses are fetched. Hidden instructions are a lead to investigate, not proof of intent |

### Endpoints

All paths start with `/api/v1/brands/{brand_id}`.

| Method and path | Purpose |
|---|---|
| `GET /accuracy` | Rates, weekly change, diagnosis and perception |
| `GET /claims` | Claims with question, model and cited pages |
| `POST /claims/review-queue` · `PUT /claims/{claim_id}/review` | Draw random claims and record a human verdict |
| `GET, POST /prompts` · `DELETE /prompts/{prompt_id}` | Custom questions |
| `GET, POST /corrections` | Record a fix and see its measured effect |
| `GET, POST /source-checks` | Check a page for wrong facts and hidden instructions |
| `GET, POST /incidents` · `POST /incidents/{incident_id}/events` | Cases and their log |
| `POST /incidents/{incident_id}/timestamp` · `GET /incidents/{incident_id}/export` | External timestamp and evidence file |

### Upgrading an existing database

Run `alembic upgrade head` from `apps/api`. Back up first: migration 010 moves competitor scores into their own column and **deletes** competitor-tagged score rows whose competitor cannot be identified.

## Tech stack

### Backend

| Layer | Technology | Notes |
|---|---|---|
| API | FastAPI 0.111 + Uvicorn | Async, OpenAPI auto-docs |
| ORM | SQLAlchemy 2 + Alembic | Migrations 001–010 |
| Task queue | Celery + Redis | Async embedding + probe jobs |
| Stream broker | Apache Kafka (Redpanda) | Brand-events topic, multi-consumer |
| Orchestration | Apache Airflow 2.9 | Vector ETL DAGs |
| Vector DB | Qdrant | Cosine search, per-brand partitions |
| Knowledge graph | Neo4j 5 | `(Brand)-[:ASSOCIATED_WITH]->(Concept)` |
| Cache | Redis 7 | Embedding cache, rate limits, Celery |
| Relational DB | PostgreSQL 16 | Orgs, brands, scores, alerts, jobs |
| Language | Python 3.12 | Strict mypy, Ruff, Pydantic v2 |

### Frontend

| Layer | Technology | Notes |
|---|---|---|
| Framework | Next.js 14 (App Router) | React Server Components |
| Charts | Recharts | SPS trend lines, cluster radar |
| Server state | TanStack Query v5 | Hooks per resource |
| Client state | Zustand | Auth context |
| Product tour | Shepherd.js | Onboarding walkthrough |
| Analytics | PostHog | Funnel + feature flags |
| Error tracking | Sentry 8 | Frontend + backend |

### ML / AI

| Model | Usage | Schedule |
|---|---|---|
| `text-embedding-3-small` | Vector generation (1536-dim) | Every scan job |
| `gpt-6-luna` | Daily probing, and the claim judge | `PROBE_DAILY_MODEL`, `JUDGE_MODEL` |
| `gemini-3.8-flash` | Weekly probing | `PROBE_WEEKLY_MODEL` |
| `claude-haiku-5-5` | Weekly probing | `PROBE_WEEKLY_MODEL` |

## Project structure

```
hallucin8/
├── apps/
│   ├── api/                       FastAPI backend (Python 3.12)
│   │   ├── models/                SQLAlchemy ORM models
│   │   │   ├── brand.py           BrandORM + BrandManifest
│   │   │   ├── onboarding.py      OrganizationORM, OnboardingStateORM, NpsResponseORM
│   │   │   ├── scan_job.py        ScanJobORM
│   │   │   ├── sps_score.py       SPSScoreORM
│   │   │   ├── probe_result.py    ProbeResultORM (hallucination records)
│   │   │   ├── accuracy.py        Claims, custom prompts, corrections, incidents, source checks
│   │   │   ├── db.py              AlertORM, AlertRuleORM, AlertNotificationORM
│   │   │   ├── embedding_cost.py  EmbeddingCostORM (cost tracking per dag_run)
│   │   │   ├── api_key.py         ApiKeyORM
│   │   │   └── webhook.py         WebhookEndpointORM
│   │   ├── routers/               API endpoints (/api/v1/...)
│   │   │   ├── admin.py           Internal admin panel — org list, scan jobs, costs, NPS, DB ops
│   │   │   ├── brands.py          Brand CRUD + seed endpoint
│   │   │   ├── accuracy.py        Accuracy, claims, prompts, corrections, source checks
│   │   │   ├── incidents.py       Cases and evidence export
│   │   │   ├── onboarding.py      Signup, wizard steps, demo seed
│   │   │   ├── alerts.py          Alert management + acknowledgement
│   │   │   └── scan_jobs.py       Job dispatch + status polling
│   │   ├── services/              Business logic (cost guard, circuit breaker, reports)
│   │   ├── middleware/            Request ID, metrics, security headers, HSTS
│   │   ├── migrations/            Alembic migrations (001–010)
│   │   └── auth/                  API key hashing + org context extraction
│   ├── dashboard/                 Next.js 14 frontend
│   │   └── src/
│   │       ├── app/
│   │       │   ├── (dashboard)/   Authenticated dashboard routes
│   │       │   │   ├── dashboard/ Overview page
│   │       │   │   ├── brands/    Brand registry + create modal
│   │       │   │   ├── alerts/    Alert feed with severity filters
│   │       │   │   └── info/      Product overview (Business + Engineering views)
│   │       │   └── (admin)/       Admin panel routes
│   │       │       ├── admin/     Overview + data management
│   │       │       ├── admin/orgs/
│   │       │       ├── admin/scan-jobs/
│   │       │       ├── admin/costs/
│   │       │       └── admin/nps/
│   │       ├── components/        Nav, DemoInit, Eyebrow, ...
│   │       ├── hooks/             TanStack Query hooks (useBrands, useAlerts, ...)
│   │       └── lib/               brand-tokens.ts, api-client.ts, posthog, feature-flags
│   └── workers/                   Celery async workers
│       ├── services/              Probe pipeline (ask, judge, store, alert)
│       ├── consumers/             Kafka consumers (dedup, enrichment, routing)
│       └── tasks/                 Celery tasks (scan, embedding)
├── infra/
│   ├── airflow/dags/              Airflow DAG definitions
│   ├── kafka/                     Topic configs + Avro schemas
│   ├── neo4j/                     Cypher queries + schema
│   ├── monitoring/                Prometheus config + Grafana dashboards
│   └── vector-db/                 Qdrant collection configs
├── ml/
│   ├── embeddings/                Embedding service (OpenAI + circuit breaker + cost guard)
│   ├── clustering/                t-SNE / UMAP projection
│   ├── hallucination/             Prober, prompts and claim checking
│   ├── llm/                       OpenAI, Gemini and Claude clients
│   ├── safety/                    Page fetcher, hidden-text scanner, evidence chain
│   ├── stats/                     Intervals, calibration, change detection
│   └── scoring/                   SPS computation
├── tests/
│   ├── unit/
│   ├── integration/
│   └── k6/                        Load tests (100 VU, P95 < 200ms threshold)
├── docs/
│   ├── runbooks/                  On-call runbooks (Kafka lag, high cost, Qdrant unavailable)
│   └── security/                  SOC 2 gap analysis + pentest scope
├── scripts/                       One-off utility scripts
├── docker-compose.yml
├── pyproject.toml
├── PLAN.md                        Sprint roadmap
├── BRAND.md                       Design system — all UI decisions reference this
└── CLAUDE.md                      AI agent instructions for this codebase
```
