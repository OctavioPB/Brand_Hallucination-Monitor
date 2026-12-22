# Security overview

> Technical reference for [hallucin8 · Brand Hallucination Monitor](../../README.md).

## Security

- API keys stored as **PBKDF2-HMAC-SHA256 hashes** with a random 32-byte salt; the raw value is returned once at creation and never persisted
- Strict **per-org row isolation** — all queries are scoped by `organization_id`
- **GDPR right to erasure** — `DELETE /api/v1/organizations/{id}` cascades all data including Qdrant vectors and Neo4j nodes
- **Security headers** — full CSP, HSTS (production), X-Frame-Options DENY, Permissions-Policy
- **Circuit breakers** on all external API calls (OpenAI, Resend) — prevents cascade failures
- **Daily spend caps** enforced before any OpenAI call — configurable via `MAX_DAILY_SPEND_USD`
- SOC 2 gap analysis: `docs/security/soc2_gap_analysis.md`
- Penetration test scope: `docs/security/pentest_scope.md`

To report a vulnerability: **security@hallucin8.io**
