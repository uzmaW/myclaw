# Stockroom threat model

## Assets
- Tenant sales data in D1: companies, members, settings, orders, imports, reports, events, audit logs, checkout sessions.
- OAuth access tokens for `https://stockroom-sales.meenathemes.workers.dev/mcp`.
- Internal REST API shared-secret (`INTERNAL_TOKEN`).
- User and company Durable Objects: drafts, rate limits, subscriptions, metric counters.
- Stripe webhook signing secret.
- Skill documents and MCP Apps widgets (`ui://stockroom/*`).

## Trust boundaries
1. **Client -> Stockroom MCP (`/mcp`)**: bearer token must be valid for Stockroom’s resource and `mcp:tools` scope. Stockroom does not trust client-supplied tenant/user/role headers on `/mcp`.
2. **Stockroom -> `stockroom-auth`**: Stockroom calls `/identity` with the bearer token and requires the returned `audience` exactly equals `AUTH_AUDIENCE`.
3. **Claw -> Stockroom REST (`/api/*`)**: internal key is passed out of band. Tenant/user headers are metadata only; role is still resolved from Stockroom membership.
4. **Stripe -> Stockroom**: webhook signature must verify using `STRIPE_WEBHOOK_SECRET`.
5. **Stockroom -> webhook consumer**: HTTPS-only, secret signed with HMAC SHA-256.

## Primary threats and mitigations
- **Cross-tenant read/write**: every D1 query filters by `company_id`; membership and role are re-read per request; DOs are keyed by `companyId:userId` or `companyId`. Covered by tests for orders, reports, tasks, events, skills, drafts and plans.
- **Token audience confusion**: Stockroom rejects tokens whose identity response has another `audience`. This prevents Claw tokens from reaching Stockroom if auth policies diverge later.
- **Privilege escalation via internal REST**: `/api/*` still resolves member role from D1 and rejects unknown members. `x-stockroom-role` cannot grant owner/admin by itself.
- **Prompt/tool injection through documents**: skills are split into shared and tenant-private content; private content is never written to public cache and is never returned to another tenant. Widget resources remain server-owned.
- **DoS / billing abuse**: per-user and per-tool rate limit plus monthly CompanyMeter quota. Failed quota returns 402 and does not run the tool.
- **Replay/duplicated events**: order import retries are idempotent by `(import_id, import_row)`; Stripe webhook event IDs are deduplicated in D1; event cursors are tenant scoped.
- **Webhook SSRF**: webhook URLs must be HTTPS. Secrets must use `whsec_` shape. Delivery failures are retried by queue and sent to DLQ after max retries.
- **Stale revoked access**: workflow report tasks are cancelled when original owner loses membership.
- **Sensitive logging**: structured logs contain trace IDs, tool, tenant, user, duration, plan usage and error type. No bearer tokens, secrets, or customer payload bodies are logged.

## Residual risks
- MCP Apps hosts are browser clients; they must honor server-provided resource metadata and must not cache private skills.
- Real OAuth device locations and device compromise remain outside Stockroom control.
- Operational security of Stripe and auth-worker secrets depends on Cloudflare secret storage.