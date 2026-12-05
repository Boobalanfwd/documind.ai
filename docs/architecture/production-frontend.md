# Phase 9 · Production-oriented frontend

The Next.js frontend provides a responsive workspace UI on top of the Phase 8 API. It uses TypeScript, Tailwind CSS 4, reusable shadcn-style primitives and Lucide icons. Feature code is grouped under `frontend/src/features`; page routes stay in `frontend/app`.

## Session and API flow

The browser calls a same-origin Next.js API proxy. The proxy forwards requests to `API_BASE_URL` (default `http://127.0.0.1:8000`), adds the server-held bearer token and workspace ID, rotates refresh tokens after an API 401, and sets HttpOnly, SameSite cookies for the access and refresh tokens. The browser never reads either token. `proxy.ts` redirects visitors without an access cookie from workspace routes; the backend remains responsible for validating each token and checking workspace membership on every protected request.

The active workspace is stored in a server-only cookie. Requests pass it as `X-Workspace-ID`. Workspace changes remain subject to backend membership checks. When deploying across origins, serve the frontend and API through the same origin or configure the reverse proxy so cookies remain first-party. Set `API_BASE_URL` only in the Next.js server environment.

## Main flows

- **Registration and login:** accessible forms use browser email/password constraints and surface API errors. The backend enforces the 12-character minimum. The session provider loads the user and available workspaces.
- **Document library:** uploads support drag/drop and file selection, show byte upload progress, search and status filters, preview PDFs, retry failed jobs and request safe deletion. A progress EventSource receives state updates; polling the progress endpoint provides a fallback, and EventSource reconnects automatically.
- **AI workspace:** a three-pane desktop layout keeps conversation history and multi-document selection beside the chat and source preview. On narrow screens the navigation moves to the bottom and the evidence panel becomes an overlay. Answers stream as a single final SSE event after server validation, so unsupported tokens are never displayed. A failed answer request is not automatically replayed because it persists messages; the user can retry from the restored question text.
- **Answer states:** supported, partially supported, conflicting sources, insufficient evidence and validation failure each have separate descriptions and styles. Citation links open the document at the cited page and show saved evidence. If a citation includes normalized or page-sized bounding-box coordinates, the preview overlays a highlight; the current Phase 5 parser usually supplies page/slide/sheet/line references without bounding boxes, so those sources show their page and excerpt instead.
- **Feedback and usage:** answer feedback is written through the API. The usage page summarizes workspace document/job/chat records. Exact token and billing totals are not exposed by the current backend, and the UI states that limit.
- **Preferences:** light/dark theme is stored locally on the device. Account and workspace identity are read-only because the Phase 8 API does not yet expose profile/password administration.

## Test and run

Set up dependencies, start the infrastructure and API as described in the root README, then run `make web`. Registration creates a workspace; use Documents to upload a supported file, wait until it is ready, and ask a question in AI workspace. The endpoint contract and backend extraction limits are documented in [Production backend](production-backend.md) and [Document ingestion](document-ingestion.md).

`cd frontend && npm run test:components` renders shared status components and verifies their user-facing labels. `npm test` starts the Next.js development server and runs Playwright against mocked API responses for form constraints, auth-route protection, upload progress, indexing, chat, answer state, citations, copy/feedback, and a mobile viewport. These are browser-flow tests; a real infrastructure acceptance run still requires the backend live integration gate.
