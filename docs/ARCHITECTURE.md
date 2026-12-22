# Architecture

> Technical reference for [hallucin8 · Brand Hallucination Monitor](../README.md).

## Architecture

```
External sources (mentions, reviews)        LLM Probe Engine (GPT-4o · Gemini · Claude)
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

**Semantic Proximity Score (SPS)** — cosine similarity between a brand's mean embedding and a concept anchor vector in the 1536-dimensional space of `text-embedding-3-small`. Computed independently per intent cluster per LLM.

```
SPS(b, c) = cos(b, c) = (b · c) / (‖b‖ · ‖c‖)    b, c ∈ ℝ¹⁵³⁶
```

**Brand Hallucination** — when a probed LLM associates a brand with false attributes, conflates it with a competitor, or outputs a regulatory claim that must not be attributed to the brand. Detected against the brand manifest.

**Brand Manifest** — the ground truth each org defines: `true_attributes`, `false_attributes`, `competitor_list`, `regulatory_claims_to_avoid`. All hallucination detection is relative to this manifest.

**Intent Clusters** — six pre-defined semantic buckets used as scoring dimensions: `reliability · innovation · pricing_value · market_leadership · compliance · support_quality`.

## Tech stack

### Backend

| Layer | Technology | Notes |
|---|---|---|
| API | FastAPI 0.111 + Uvicorn | Async, OpenAPI auto-docs |
| ORM | SQLAlchemy 2 + Alembic | Migrations 001–009 |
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
| GPT-4o | Brand perception probing | Configurable |
| Gemini 1.5 Pro | Deep brand probing | Configurable |
| Claude Opus | Probe cross-validation | Configurable |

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
│   │   │   ├── db.py              AlertORM, AlertRuleORM, AlertNotificationORM
│   │   │   ├── embedding_cost.py  EmbeddingCostORM (cost tracking per dag_run)
│   │   │   ├── api_key.py         ApiKeyORM
│   │   │   └── webhook.py         WebhookEndpointORM
│   │   ├── routers/               API endpoints (/api/v1/...)
│   │   │   ├── admin.py           Internal admin panel — org list, scan jobs, costs, NPS, DB ops
│   │   │   ├── brands.py          Brand CRUD + seed endpoint
│   │   │   ├── onboarding.py      Signup, wizard steps, demo seed
│   │   │   ├── alerts.py          Alert management + acknowledgement
│   │   │   └── scan_jobs.py       Job dispatch + status polling
│   │   ├── services/              Business logic (cost guard, circuit breaker, reports)
│   │   ├── middleware/            Request ID, metrics, security headers, HSTS
│   │   ├── migrations/            Alembic migrations (001–009)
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
│   ├── hallucination/             Hallucination detection pipeline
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
