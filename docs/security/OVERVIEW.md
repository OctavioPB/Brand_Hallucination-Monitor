# Security overview

> Technical reference for [hallucin8 · Brand Hallucination Monitor](../../README.md).

## Security

- API keys stored as **SHA-256 hashes** of 256-bit random values; the raw value is returned once at creation and never persisted
- **Per-org isolation in the application** — API queries filter by `organization_id`. PostgreSQL Row-Level Security is **not** enabled, so a query that omits the filter is not caught by the database
- **GDPR right to erasure** — `DELETE /api/v1/organizations/{id}` cascades all data including Qdrant vectors and Neo4j nodes
- **Security headers** — full CSP, HSTS (production), X-Frame-Options DENY, Permissions-Policy
- **Circuit breakers** on all external API calls (OpenAI, Resend) — prevents cascade failures
- **Daily spend caps** enforced before any OpenAI call — configurable via `MAX_DAILY_SPEND_USD`
- SOC 2 gap analysis: `docs/security/soc2_gap_analysis.md`
- Penetration test scope: `docs/security/pentest_scope.md`

To report a vulnerability: **security@hallucin8.io**
