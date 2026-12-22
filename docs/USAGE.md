# Dashboard guide

> Technical reference for [hallucin8 · Brand Hallucination Monitor](../README.md).

## Dashboard pages

| Route | Description |
|---|---|
| `/dashboard` | Overview — SPS trend charts, recent alerts, brand health KPIs |
| `/brands` | Brand registry — list all brands, create new brand with manifest and optional seed data |
| `/brands/[id]` | Brand detail — accuracy, facts, cases and scores ([tabs](#brand-detail-tabs)) |
| `/alerts` | Alert feed — severity filter, acknowledge, view linked probe results |
| `/info` | Product overview — Business view and Engineering view with architecture diagram |
| `/admin` | Admin overview — org KPIs, data management (clear DB / seed AcmeCorp) |
| `/admin/orgs` | All organizations — plan, brand count, scan count, spend, onboarding status |
| `/admin/scan-jobs` | All scan jobs — status filter, job type, timestamps |
| `/admin/costs` | Embedding cost breakdown by job type — 7d / 30d / 90d |
| `/admin/nps` | NPS responses — score, comment, trigger, computed NPS metric |

Admin routes are protected by `X-Admin-Secret` header (`ADMIN_SECRET` env var, default `change-me-admin-secret`).

## Brand detail tabs

| Tab | Use it to |
|---|---|
| **Accuracy** | See how often AI answers are wrong, what changed this week, and which claims are wrong. Select claims to open a case |
| **Facts** | Add the facts that answers are checked against, and your own questions |
| **Cases** | Keep evidence, log notices, record corrections and check a page |
| **Answers** | Read the full AI answers |
| **Media Association** | See how public mentions relate to each topic. This is not what AI models answer |
| **Vector Map** · **Competitors** | Compare the brand with topics and competitors |

**Start with Facts.** An answer can only be called wrong if it contradicts a fact you entered. Use one short fact per line, and set an end date when it stops being true.

**Run Scan needs a worker.** Without one, the job stays queued:

```bash
celery -A apps.workers.celery_app worker
```

On Windows, add `--pool=solo`.

**Read the range, not only the percentage.** "8% (4% to 17%)" means the true rate could plausibly be anywhere in that range. "No clear change" means the difference is within normal variation.

**Review random claims.** Automatic checks make mistakes. Once 20 flagged and 20 other claims are reviewed for a model, its rate is corrected.
