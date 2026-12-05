# Phase 1 system design

## Deployment view

```mermaid
flowchart LR
    User[Browser] -->|HTML over HTTP| Web[Next.js server]
    Web -->|GET readiness| API[FastAPI modular monolith]
    API -->|SELECT 1| PG[(PostgreSQL)]
    API -->|List collections| Q[(Qdrant)]
    API -->|PING| R[(Redis)]
    API -->|Readiness GET| M[(MinIO)]
```

The developer runs both application processes on the host for short edit cycles. Compose owns the four storage processes and named volumes. Loopback port mappings keep development traffic local. The server-rendered page requests current status on every visit and handles an unreachable API separately from a reachable API reporting a failed dependency. The browser receives only the service names and availability. Adding workers later means starting another entry point from the same backend release.

## Request and dependency view

```mermaid
sequenceDiagram
    participant C as Next.js server
    participant H as HTTP middleware and route
    participant U as Readiness use case
    participant A as Infrastructure adapters
    C->>H: GET /api/v1/health/ready
    H->>H: Allocate request ID
    H->>U: Check injected probe functions
    U->>A: Concurrent, individually bounded calls
    A-->>U: Success or driver failure
    U-->>H: Domain service health values
    H-->>C: 200 or 503, JSON, request ID
    H->>H: Emit structured access event
```

| Layer | Implemented responsibility | Permitted dependency |
|---|---|---|
| Domain | Immutable service-health result | Python standard library |
| Application | Run asynchronous probe callables and isolate each failure | Domain, standard library |
| Infrastructure | Load validated settings, create clients, issue protocol operations and close resources | Application contract and driver libraries |
| Presentation | Map results to HTTP, assign request IDs, sanitize errors and serialize access logs | Application and FastAPI |
| Composition root | Wire lifespan, concrete probe implementations, middleware and routes | All outer components |

A probe's interface is an asynchronous callable that completes or raises. This is sufficient to substitute a test double. A repository interface will become meaningful with the first persisted business entity. The application layer owns the timeout so one stalled adapter cannot prevent reporting results from the others. The bound applies to cooperative asynchronous I/O. Running a blocking driver on the event loop would break that assumption.

## What each result proves

| Probe | Success demonstrates | Remaining uncertainty |
|---|---|---|
| Liveness | The API process can serve HTTP | Dependencies may be down |
| PostgreSQL | Configured role can connect to the configured database and execute SQL | Table permissions and migrations come later |
| Qdrant | The configured API key can read collection metadata | Search quality and tenant filters come later |
| Redis | The authenticated connection can execute PING | Worker delivery and backlog come later |
| MinIO | The object server reports readiness | Bucket policy, signing and read/write access come with storage integration |

Each readiness call opens one PostgreSQL connection. HTTP and Redis clients are lifespan-scoped and reused. Frequent polling across many replicas can exhaust connection budgets. Measure before introducing a pool or a short-lived readiness cache. A failed service returns HTTP 503 and keeps its siblings' individual results. A malformed request returns a stable error code and request ID. Raw URLs, headers, query text, credentials and driver messages are excluded from application access events.

## Follow the dependencies in the running code

FastAPI dispatches a path operation and validates its return model. Uvicorn owns the listening socket and ASGI event loop. Pydantic checks configuration types and masks secret fields, while pydantic-settings reads the environment and dotenv file. Psycopg speaks PostgreSQL's wire protocol and redis-py handles Redis authentication and commands. HTTPX provides one asynchronous HTTP client for Qdrant and MinIO. A dedicated vector SDK or S3 SDK adds little to these two read-only probes.

Next.js renders the status response on the server using React. Tailwind compiles utility classes into CSS. Strict TypeScript catches incorrect component contracts; runtime checks still validate the network response. The current page needs only native HTML controls. Add shadcn/ui components when document workflows introduce a richer interaction.

The production build and browser smoke test verify the JavaScript boundary. Ruff enforces Python lint and format rules, mypy checks the typed backend, and Pytest exercises both the application use case and the HTTP interface. npm's lockfile and uv.lock capture the versions that worked together.
