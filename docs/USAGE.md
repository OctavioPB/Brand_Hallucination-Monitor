# Dashboard guide

> Technical reference for [hallucin8 · Brand Hallucination Monitor](../README.md).

## Dashboard pages

| Route | Description |
|---|---|
| `/dashboard` | Overview — SPS trend charts, recent alerts, brand health KPIs |
| `/brands` | Brand registry — list all brands, create new brand with manifest and optional seed data |
| `/brands/[id]` | Brand detail — per-cluster SPS history, probe results, hallucination log |
| `/alerts` | Alert feed — severity filter, acknowledge, view linked probe results |
| `/info` | Product overview — Business view and Engineering view with architecture diagram |
| `/admin` | Admin overview — org KPIs, data management (clear DB / seed AcmeCorp) |
| `/admin/orgs` | All organizations — plan, brand count, scan count, spend, onboarding status |
| `/admin/scan-jobs` | All scan jobs — status filter, job type, timestamps |
| `/admin/costs` | Embedding cost breakdown by job type — 7d / 30d / 90d |
| `/admin/nps` | NPS responses — score, comment, trigger, computed NPS metric |

Admin routes are protected by `X-Admin-Secret` header (`ADMIN_SECRET` env var, default `change-me-admin-secret`).
