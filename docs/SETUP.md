# Setup

> Technical reference for [hallucin8 · Brand Hallucination Monitor](../README.md).

## Prerequisites

- Docker Desktop 4.x (or Docker Engine + Compose v2)
- Python 3.12+
- Node.js 20+
- OpenAI API key

Optional (full feature set):
- Gemini API key — multi-model probing
- Resend API key — alert emails and onboarding sequence
- Sentry DSN — error tracking

## Quick start

### 1. Clone and configure

```bash
git clone https://github.com/OctavioPB/Brand_Hallucination-Monitor.git
cd Brand_Hallucination-Monitor
cp .env.example .env.local
```

Edit `.env.local` — minimum required:

```bash
OPENAI_API_KEY=sk-...
JWT_SECRET=<strong-random-string>
```

All other variables have working defaults for local development.

### 2. Install dependencies

```bash
# Python
pip install -e ".[dev]"

# Frontend
cd apps/dashboard && npm install
```

### 3. Start infrastructure

```bash
docker-compose up -d
```

Starts: PostgreSQL 16, Redis 7, Qdrant, Neo4j 5, Redpanda (Kafka).

### 4. Run migrations

```bash
cd apps/api && alembic upgrade head
```

### 5. Start the API

Run from the project root:

```bash
uvicorn apps.api.main:app --reload --port 8000
```

Swagger UI: [http://localhost:8000/api/docs](http://localhost:8000/api/docs)

### 6. Start the dashboard

```bash
cd apps/dashboard && npm run dev
```

Dashboard: [http://localhost:3000](http://localhost:3000)

The dashboard auto-seeds the AcmeCorp demo org on first visit and stores the API key in `localStorage` under `hallucin8_api_key`.

### 7. Seed demo data manually (optional)

```bash
curl -X POST http://localhost:8000/api/v1/onboarding/demo/seed
```

Creates `AcmeCorp` pre-populated with SPS scores across 6 clusters (14-day history), fictional AI answers with checked claims, and baseline alerts.

### 8. Create your own org and trigger a scan

Scans run in a Celery worker, which Docker Compose does not start. From the repository root, in a second terminal:

```bash
celery -A apps.workers.celery_app worker   # on Windows add --pool=solo
```

Scans call paid AI provider APIs. `MAX_DAILY_PROBE_COST_USD` limits the daily spend per organization.

```bash
# Sign up — returns your API key
curl -X POST http://localhost:8000/api/v1/onboarding/signup \
  -H "Content-Type: application/json" \
  -d '{"email": "you@company.com", "org_name": "My Company"}'

# Trigger a scan (replace <api-key> and <brand-id>)
curl -X POST http://localhost:8000/api/v1/scan-jobs \
  -H "X-API-Key: <api-key>" \
  -H "Content-Type: application/json" \
  -d '{"brand_id": "<brand-id>", "job_type": "llm_probe"}'
```

## Optional profiles

### Airflow (Vector ETL orchestration)

```bash
docker-compose --profile airflow up -d
```

Airflow UI: [http://localhost:8085](http://localhost:8085) · `admin / admin`

DAGs:
- `dag_vector_etl` — daily embedding pipeline
- `dag_weekly_report` — Sunday 08:00 UTC brand safety report
- `dag_backup` — daily 02:00 UTC PostgreSQL + Neo4j → GCS
- `dag_onboarding_emails` — D+3 / D+7 email sequence

### Monitoring (Prometheus + Grafana)

```bash
docker-compose --profile monitoring up -d
```

- Prometheus: [http://localhost:9090](http://localhost:9090)
- Grafana: [http://localhost:3001](http://localhost:3001) · `admin / admin`

Pre-loaded dashboards: Kafka consumer lag, embedding costs, Airflow DAG health.

### Start everything

```bash
docker-compose --profile airflow --profile monitoring up -d
```

## Service URLs (local dev)

| Service | URL | Credentials |
|---|---|---|
| Dashboard | http://localhost:3000 | — |
| API | http://localhost:8000 | — |
| API docs | http://localhost:8000/api/docs | — |
| Qdrant UI | http://localhost:6333/dashboard | — |
| Neo4j Browser | http://localhost:7474 | `neo4j / hallucin8pass` |
| Redpanda Console | http://localhost:8080 | — |
| Airflow | http://localhost:8085 | `admin / admin` |
| Prometheus | http://localhost:9090 | — |
| Grafana | http://localhost:3001 | `admin / admin` |
