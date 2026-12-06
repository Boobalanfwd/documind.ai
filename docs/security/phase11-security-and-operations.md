# Phase 11 security and reliability review

Review date: 2026-12-06. Scope: the checked-in FastAPI/Next.js application, worker paths, migrations, Qdrant scoping, and current automated tests. This is an engineering review, not a penetration test or production-readiness attestation.

## Threat model

### Assets and trust boundaries

- User credentials, access and refresh tokens, workspace membership, conversations, audit and usage records.
- Original uploaded files, extracted text, embeddings, citations, and derived answer content.
- PostgreSQL, Redis/Celery, Qdrant, and S3-compatible object storage.
- LLM and embedding provider credentials and submitted document/query content.
- Trust boundaries: browser to Next.js cookie proxy; Next.js to FastAPI; FastAPI to PostgreSQL/Redis/Qdrant/object storage; worker to those stores; application to external model providers; uploaded bytes and extracted content to parsers and prompts.

### STRIDE review and controls

| Threat | Relevant control in this repository | Residual concern |
| --- | --- | --- |
| Spoofing / stolen credentials | scrypt password hashes, HMAC access tokens with fixed algorithm/issuer/type/expiry, opaque refresh tokens stored as hashes, rotation and family revocation, HttpOnly cookies | Password reset, MFA, session revocation for already-issued access tokens, and key rotation automation are not implemented. |
| Tampering / replay | parameterized SQL, transactional refresh rotation, deterministic vector IDs, ingestion generation fencing and outbox, same-origin check for cookie-authenticated mutating BFF calls | Duplicate refresh requests can invalidate a token family; this is safe but can force re-login. |
| Repudiation | request IDs, audit events, usage records | Audit retention, export, tamper-evident storage and operator alerting are deployment responsibilities. |
| Information disclosure / BOLA | workspace membership dependency, workspace predicates on document and conversation lookups, trusted RAG scope built from indexed PostgreSQL rows, workspace and document filters in Qdrant; tenant-crossing retrieval test | Isolation is application-enforced, not PostgreSQL RLS. A future repository/vector call that omits a trusted scope could regress. |
| Denial of service | request field limits, upload byte ceiling, ZIP entry/expansion bounds, parser row/cell/page limits, Celery hard/soft time limits, provider deadlines, Redis quotas | Parser CPU/memory limits are worker/container-level. PostgreSQL application connections are opened per operation; use PgBouncer or implement a bounded pool before multi-replica load. |
| Elevation / unsafe content | allowlisted extensions, signature checks, declared MIME consistency, optional ClamAV scanning (mandatory configuration in production), untrusted-document prompt rules, validated citations, no raw generation streaming | ClamAV must be deployed and kept current. LLM verification and prompt-injection defense are probabilistic, not guarantees. |

## Findings and disposition

Priorities: **P0** immediate cross-tenant compromise; **P1** high impact; **P2** material defense/reliability issue; **P3** operational hardening.

| ID | Priority | Finding | Status |
| --- | --- | --- | --- |
| S11-01 | P1 | Office Open XML upload archives could expand substantially during parsing. | Fixed: central-directory count, total uncompressed size, per-entry size, and compression-ratio ceilings are enforced before storage. |
| S11-02 | P1 | Upload MIME claims were ignored and uploads had no malware scanner integration. | Fixed: MIME mismatch is rejected; ClamAV INSTREAM adapter fails closed when enabled; production configuration refuses to start with scanning disabled. Deployment must provide a reachable daemon. |
| S11-03 | P1 | Cookie-backed state-changing proxy calls did not compare the browser Origin. | Fixed: all non-GET/HEAD proxy requests require an exact same-origin `Origin`; regression test added. |
| S11-04 | P1 | Cross-tenant query escape could expose retrieved evidence. | Existing design scopes document selection in PostgreSQL, builds the retrieval scope server-side, requires workspace and document filters in Qdrant, and filters returned metadata again. Existing Qdrant isolation test is retained; more live multi-tenant tests should run against the production topology. |
| S11-05 | P2 | One general per-user limit allowed expensive upload and RAG routes to consume disproportionate resources. | Fixed: configurable independent API, upload, and RAG minute limits. Redis is reused from a bounded pool and closed on API shutdown. Limits fail closed if Redis is unavailable. |
| S11-06 | P2 | API security headers were not consistently set. | Fixed: nosniff, frame denial, referrer and permissions policy, restrictive framing/base CSP; API responses default to no-store. |
| S11-07 | P2 | PostgreSQL repository methods create a connection per operation instead of using a bounded application pool. | Open: deploy behind PgBouncer with a bounded pool, or migrate repositories to a shared `psycopg_pool` before horizontal scaling. Current per-operation connection churn is not load-qualified. |
| S11-08 | P2 | No upload retention, backup, restore, or cross-store reconciliation runbook was checked in. | Addressed operationally below; retention period and backup schedule remain operator choices. |
| S11-09 | P2 | Prompt injection and unsupported-answer defense cannot establish truth in all cases. | Existing Phase 7 controls treat source text as data, validate citation IDs, bound retries and abstain; residual LLM verification failure remains. |
| S11-10 | P3 | Dependency audit and repeatable load-test entry points were absent. | CI audit and k6 script added. A vulnerability database could not be reached from this execution environment; k6 load tests require a running stack and seeded authorized account and were not run here. |

## Security checks

- **SQL injection:** repository queries use parameter binding; dynamic Qdrant field filters are constructed from internal strategy code and fixed metadata keys. Do not concatenate user-provided SQL or collection names.
- **XSS:** UI text is rendered by React escaping. Original files are downloaded as attachments with `nosniff`; do not render extracted HTML or markdown as trusted markup.
- **CSRF:** browser BFF mutation routes require exact same-origin `Origin`; auth cookies remain HttpOnly and SameSite=Lax. Keep this check if adding methods or proxy routes.
- **SSRF:** current API accepts files and IDs, not fetch URLs. Provider, database, vector and object endpoints come from operator configuration. Do not expose these settings as user input; constrain egress in deployment.
- **CORS:** API origins are explicit configuration, credentials are disabled, methods and headers are allowlisted. Keep production origins exact; never use `*` with credentials.
- **Prompt injection/data leakage:** retrieved documents are untrusted, provider logging omits prompts/source content by default, scope is server-derived, and SSE sends only the validated final answer. External LLM providers still receive question and selected evidence; configure them under the applicable data-processing policy.
- **Secrets:** `.env` is for local development only. Use a managed secret store in deployments, rotate database/vector/object/LLM credentials, and never include secrets in images, logs or CI output. The production app rejects the development signing key and requires malware scanning configuration.

## Operational reliability

- Celery uses JSON serialization, late acknowledgement, reject-on-worker-loss, prefetch 1, hard/soft task deadlines, bounded retries with exponential delay/jitter, a transactional ingestion outbox, stale-work recovery, idempotent chunk IDs, and a generation fence. Keep worker and beat processes supervised; graceful shutdown should use Celery's TERM handling and allow active tasks to drain within the deployment termination grace period.
- An upload reserves metadata, stores bytes under a server-generated workspace key, and commits a durable outbox transition. A failure between object storage and PostgreSQL can leave an orphan object or an uploaded row; monitor stale `UPLOADED` records and reconcile object keys against database rows. Deletion marks `DELETING`, removes Qdrant points and the object, then removes the database row; retries are safe because S3 delete is idempotent and vector deletion is repeatable.
- Apply CPU/memory/PID limits to parser workers and isolate them from the API. ClamAV scanning is bounded by a timeout and a file-size cap. Use a restricted network policy for workers and a least-privilege database user.
- **Backups:** schedule encrypted PostgreSQL logical backups and consistent snapshots of Qdrant and object storage; protect Redis persistence if queued jobs must survive host loss. Store backups off-host with access logging and retention. A PostgreSQL-only backup is not a complete document backup.
- **Restore:** restore PostgreSQL, Qdrant, and objects from a coordinated recovery point into an isolated environment; validate counts and checksums, run the reconciliation checks, then enable API/worker traffic. Reindex from source objects when vector state is missing or inconsistent. Perform and record periodic restore drills; this repository does not claim a tested RPO/RTO.
- **Cross-system checks:** compare indexed documents and chunk counts between PostgreSQL and Qdrant by workspace/document/version; find missing source objects and orphan keys; inspect stale `QUEUED`/processing/`DELETING` statuses and outbox age. Do not repair by deleting tenant data without an audited, scoped operation.
- **Dependency scanning:** CI runs `uv audit --locked` and `npm audit --audit-level=high`. The local npm offline advisory cache reported 0 findings across 291 resolved packages on 2026-12-06; that is not a current online audit. `uv audit --locked` could resolve the 236-package lock but could not reach its advisory service in this environment. CI results must be reviewed and acted on; a clean scan is not proof of safety.

## Load test and measurement record

`loadtest/api.js` exercises liveness, authorized document listing and (when document IDs are supplied) RAG requests with a ramp of 1, 5 and 10 virtual users. Run against a disposable, seeded environment with a test account and an approved model budget:

```sh
k6 run -e API_BASE_URL=http://127.0.0.1:8000 \
  -e ACCESS_TOKEN="$ACCESS_TOKEN" -e WORKSPACE_ID="$WORKSPACE_ID" \
  -e DOCUMENT_IDS="$DOCUMENT_IDS" loadtest/api.js
```

**Measured load results: not collected.** This session did not have outbound access for installing tools and did not run against a seeded live PostgreSQL/Redis/Qdrant/object-storage deployment. No throughput, latency percentile or capacity claim is made. Record k6 summary output, host/container limits, data size, model, and configuration in this section after a representative run. The script's 10-user ceiling is a smoke profile, not a capacity target.

## Known limits

- Application-level tenant isolation depends on every code path retaining workspace predicates and trusted vector filters; PostgreSQL RLS is not enabled.
- Access tokens are not immediately revoked when a user is disabled; current access expiry bounds this to the configured short lifetime.
- No MFA, password reset workflow, formal incident-response rotation tool, malware signature-update monitor, retention scheduler, or independent security penetration test is included.
- An async parser task timeout cannot prevent every native library or OS-level memory exhaustion; container limits and worker isolation remain necessary.
- Passing tests, dependency scans, and this review do not establish that the application is production-ready.
