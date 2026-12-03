# Design: Module 1 — Tìm keyword & Cào metadata (LitLens / SLR Vibe Studio)

**Date:** 2026-12-02  
**Status:** proposed  
**Stack:** OpenAPI 3.1 (FastAPI + Pydantic v2 → generated TS client) + Docker Compose; Python 3.11+ (FastAPI, SQLAlchemy 2.x, Alembic) / TypeScript 5.x + Next.js 15 + React 19 + Tailwind CSS  
**SRS / PRD:** [module1-srs.md](../product/module1-srs.md)  
**Tracker:** `egbertbritannia-cpu/lit-lens` (Issues `#1`–`#35`, `#31` closed)

---

## Problem

Researchers performing a Systematic Literature Review (SLR) currently craft Boolean queries manually, run disconnected searches across OpenAlex and Semantic Scholar, normalize and deduplicate DOIs by hand, and tally PRISMA Identification numbers in spreadsheets. The existing UI prototype (`SLR Vibe Studio (giao diện Editorial).html`) runs on hard-coded in-browser sample data with no real API calls, no persistent SQLite storage, and no reproducible run logs. With requirements Q1–Q8 settled, Module 1 needs a typed, containerized, end-to-end architecture ready for parallel Sprint 1 implementation.

---

## Design

Module 1 is structured as two containerized deployables: **`slr-web`** (Next.js + React + Tailwind CSS) and **`slr-api`** (a Python 3.11+ FastAPI modular monolith backed by SQLite via SQLAlchemy 2.x + Alembic).

### Component Topology

```mermaid
flowchart LR
    U[Researcher / Reviewer Browser] -->|HTTP / JSON| WEB[slr-web<br/>Next.js + React + Tailwind<br/>TypeScript strict]
    WEB -->|Generated OpenAPI Client<br/>/api/v1/*| API[slr-api<br/>FastAPI Modular Monolith<br/>Python 3.11+ mypy --strict]

    subgraph API_MODS [slr-api Internal Modules]
        R[routers/<br/>health, queries, runs, papers]
        QE[services/query_expander.py<br/>Gemini Structured Output]
        AST[services/boolean_ast.py<br/>Parser + to_openalex / to_s2]
        RUN[services/scrape_runner.py<br/>BackgroundTasks + Active Lock]
        OA[services/openalex.py<br/>Cursor Pagination + InvIndex]
        S2[services/semantic_scholar.py<br/>Rate Queue + 429/403 Skip]
        NORM[services/normalize.py<br/>+ services/dedup.py]
        EXP[services/export.py<br/>BOM CSV + Formula Guard]
    end

    R --> QE --> AST
    R --> RUN
    R --> EXP
    RUN --> AST
    RUN --> OA
    RUN --> S2
    OA --> NORM
    S2 --> NORM
    NORM --> DB[(SQLite WAL<br/>/data/litlens.db<br/>SQLAlchemy 2.x + Alembic)]
    R --> DB

    QE -->|HTTPS| GEM[Google Gemini API]
    OA -->|HTTPS| OAPI[OpenAlex Works API]
    S2 -->|HTTPS| S2API[Semantic Scholar Graph API]
```

### Components & Responsibilities

| Component | Responsibility |
|---|---|
| **`slr-web`** (Next.js App Router) | Editorial UI matching `SLR Vibe Studio (giao diện Editorial).html` aesthetic (Fraunces/Inter/JetBrains Mono, warm `#f6f1e6` canvas, `#2f7559` accent). Consumes only the generated OpenAPI TypeScript client + Zod runtime validators. **Q6:** Module 2–4 nav items, PDF/JSON KPI pills, and "Sang Bước 2" CTA are completely hidden. |
| **`slr-api/routers`** | Thin HTTP boundary (`health`, `queries`, `runs`, `papers`). Validates inputs with Pydantic v2, translates all domain/validation errors to standard `ErrorResponse`, delegates to services. |
| **`slr-api/query_expander` + `boolean_ast`** | `QueryExpander` Protocol wraps `google-genai` structured output (`ExpandedQuery` Pydantic schema). Validates syntax via `boolean_ast` (balanced parens, max 4 concept groups, valid operators); retries Gemini up to 2 times on invalid syntax. `boolean_ast` transpiles the single AST into OpenAlex (`to_openalex`) and Semantic Scholar (`to_s2`) query strings. **Q5:** MVP targets English keywords/Boolean (`language="en"`). |
| **`slr-api/openalex` & `semantic_scholar`** | `AcademicSourceClient` async `httpx` clients (20s timeout, `tenacity` backoff + jitter honoring `Retry-After`). OpenAlex uses cursor pagination, optional polite-pool `mailto`, and inverted-index abstract reconstruction. Semantic Scholar uses Graph API with optional `x-api-key` header and rate queue; per **Q3**, when unauthenticated requests hit 429/403 after retry, the client records the source-level block and skips remaining S2 turns rather than failing the whole run. |
| **`slr-api/normalize` & `dedup`** | Pure domain logic. Normalizes DOIs (lowercase, strip URL/`doi:` prefixes, whitespace, trailing `.`), titles (`title_norm`), authors, years, and OA flags (`FR-D9` null-safe). Deduplicates by: (1) exact normalized DOI; (2) missing DOI → `title_norm` + year `±1` + `rapidfuzz` ratio `≥ 0.95` auto-merge (longest abstract, max `citations`, non-empty `oa_url`); (3) uncertain matches (`0.85 ≤ ratio < 0.95`, same year `±1`) → **do not merge**, set `possible_duplicate_of` + `duplicate_similarity` (**Q8**). When `dedup=false`, skips title merging while still enforcing `UNIQUE(doi)`. |
| **`slr-api/scrape_runner`** | Orchestrates background jobs via FastAPI `BackgroundTasks`. Enforces single active run per normalized query fingerprint (`409 Conflict`, `FR-J7`), polls cancellation token between pages (`FR-J3`), commits papers + `paper_sources` in per-page/batch DB transactions via `asyncio.to_thread`, updates live progress, and computes PRISMA Identification counts (`n_identified_total`, `n_by_source`, `n_duplicates`, `n_new`, `n_filtered_out`) directly from run results. Resets orphaned `queued`/`running` runs to `failed` on API startup so restarts never deadlock (`FR-L6`). |
| **`slr-api/export`** | Streams UTF-8 CSV with BOM (`\ufeff`), escaping cells starting with `=`, `+`, `-`, `@` with a leading `'` (`FR-X1`, `FR-X2`). Phase 2 adds BibTeX/RIS (`US-26`). |

### Data Flow & Failure Paths

1. **Query Expansion & Live Validation:**
   - User enters topic (`1..200` chars) → `POST /api/v1/queries/expand` → Gemini structured output → AST syntax check (up to 2 retries on malformed output) → returns `{boolean_query, concept_groups, notes}`.
   - User edits query in textarea → debounced `POST /api/v1/queries/validate` → parses AST → returns `{valid, errors[]}`; UI disables "Cào Metadata" if invalid.
2. **Scrape Run Execution (Happy + Partial + Cancel):**
   - User selects ≥ 1 source (`openalex`, `semantic_scholar`; Google Scholar shown disabled with tooltip per `FR-F6`), optional filters (`year_from ≤ year_to`, `min_citations ≥ 0`, `only_open_access`, `dedup`, optional `max_results` defaulting to `null` = all results per **Q4**), clicks run.
   - `POST /api/v1/runs` computes `run_fingerprint`, verifies no active `queued|running` run exists for that fingerprint (else `409`), inserts `search_runs(status='queued')`, schedules `scrape_runner`, and returns `{run_id}` immediately.
   - UI polls `GET /api/v1/runs/{run_id}` every 1.5s; closing the tab does not stop the job (`FR-J8`).
   - **Q4 pagination guard:** When `max_results` is `null`, clients fetch all available pages up to an env-configurable circuit-breaker `SCRAPE_HARD_SAFETY_CAP` (default `10000`, marked `truncated=true` if hit) and stream progress per page.
   - **Q3 / Q7 partial failure:** If OpenAlex succeeds and Semantic Scholar fails/is rate-blocked (429/403), `scrape_runner` records `source_errors["semantic_scholar"]`, persists OpenAlex papers, and sets `status='partial'`. Once an API key is added to `.env`, re-running the same query idempotently skips existing DOIs/source IDs and backfills missing S2 papers.
   - **Cancel (`POST /api/v1/runs/{run_id}/cancel`):** Sets `status='cancelled'` (or cancel flag checked before every page/commit); committed batches stay in SQLite.
3. **Results, Undo Delete & Export:**
   - `GET /api/v1/papers` queries `WHERE deleted_at IS NULL` with server-side pagination, sorting, search, source/year/OA/possible-duplicate filters.
   - `DELETE /api/v1/papers/{id}` sets `deleted_at = now()` and returns the paper snapshot so the UI toast offers "Hoàn tác" (`POST /api/v1/papers/{id}/restore`). Soft-delete preserves `paper_sources` provenance cleanly.

### Data Model (SQLite + SQLAlchemy 2.x + Alembic — Q2, Q4, Q7, Q8)

SQLite runs in `WAL` mode with `foreign_keys=ON` and `busy_timeout=5000`.

- **`search_runs`**:
  - `id` (PK), `created_at`, `started_at` (nullable), `finished_at` (nullable)
  - `status`: `Enum('queued', 'running', 'done', 'partial', 'failed', 'cancelled')` (**Q7**)
  - `keyword` (TEXT 200), `boolean_query` (TEXT), `run_fingerprint` (TEXT, indexed)
  - `sources` (JSON list), `year_from` (INT nullable), `year_to` (INT nullable), `min_citations` (INT default 0), `only_open_access` (BOOL default false), `dedup_enabled` (BOOL default true), `max_results` (INT nullable — `NULL` = unlimited per **Q4**)
  - `progress_json` (JSON: per-source `{fetched, total_available, status, truncated}`)
  - `n_identified_total` (INT), `n_by_source` (JSON dict), `n_duplicates` (INT), `n_new` (INT), `n_filtered_out` (INT)
  - `error` (TEXT nullable), `source_errors` (JSON dict nullable), `api_versions` (JSON dict: `{source: {version, called_at}}`)
- **`papers`**:
  - `id` (PK), `doi` (TEXT nullable, `UNIQUE(doi)`), `title` (TEXT), `title_norm` (TEXT, indexed), `year` (INT nullable, indexed), `authors` (JSON list), `venue` (TEXT nullable), `abstract` (TEXT nullable), `citations` (INT default 0, indexed), `is_open_access` (BOOL default false), `oa_url` (TEXT nullable)
  - `status` (TEXT default `'metadata_only'`), `possible_duplicate_of` (INT FK `papers.id` ON DELETE SET NULL, nullable, indexed — **Q8**), `duplicate_similarity` (FLOAT nullable)
  - `pdf_path` (TEXT nullable), `extracted_json` (JSON nullable) *(reserved for future modules)*
  - `first_run_id` (INT FK `search_runs.id`), `deleted_at` (DATETIME nullable, indexed), `created_at`, `updated_at`
- **`paper_sources`**:
  - `id` (PK), `paper_id` (INT FK `papers.id` ON DELETE CASCADE), `source` (`openalex | semantic_scholar`), `source_id` (TEXT), `run_id` (INT FK `search_runs.id` ON DELETE CASCADE), `raw` (JSON nullable — pruned summary or `NULL` when `STORE_RAW_JSON=false` per **Q4**), `created_at`
  - `UNIQUE(paper_id, source, source_id)` for idempotent provenance logging.

### Deployment Shape

- **Containers (`docker-compose.yml`):**
  - `slr-api`: multi-stage `python:3.11-slim` + `uv` lockfile, runs `alembic upgrade head` on entrypoint then `uvicorn slr.app.main:app`, mounts `slr_data:/data`.
  - `slr-web`: multi-stage `node:22-alpine` Next.js standalone server on `:3000`, proxies/calls `slr-api` via `NEXT_PUBLIC_API_BASE_URL` (browser) / `API_INTERNAL_URL` (SSR).
- **Secrets & Config (`.env` only, never baked into images):** `GEMINI_API_KEY`, `OPENALEX_EMAIL` (optional polite pool), `SEMANTIC_SCHOLAR_API_KEY` (optional per **Q3**), `DATABASE_URL`, `STORE_RAW_JSON`, `SCRAPE_HARD_SAFETY_CAP`.

---

## Language choices

| Component | Language | Why this one | Type gate in CI |
|---|---|---|---|
| `slr-api` (FastAPI backend, AST transpiler, API clients, `rapidfuzz` dedup, Gemini `QueryExpander`) | Python 3.11+ | Scientific/data ETL + LLM ecosystem (`google-genai`, `rapidfuzz`, `httpx`, SQLAlchemy 2.x + Alembic per Q2) | `mypy --strict` + Pydantic v2 boundary parsing |
| `slr-web` (Next.js App Router Editorial UI) | TypeScript 5.x | Browser UI with React + Tailwind CSS (per Q1) | `tsc --noEmit` (`strict: true`, `noUncheckedIndexedAccess: true`) + generated OpenAPI client + Zod |

---

## Contracts

| Boundary | Format | Source of Truth | Generated Artifacts |
|---|---|---|---|
| `slr-web ↔ slr-api` | OpenAPI 3.1 JSON | `slr-api` Pydantic v2 schemas → exported to `contracts/openapi.json` | `slr-web/src/lib/api/schema.d.ts` (`openapi-typescript`) + typed `openapi-fetch` client + Zod runtime decoders (never hand-edited) |
| `slr-api ↔ SQLite` | SQL DDL + ORM | `slr/alembic/versions/` + `slr/app/models.py` | Alembic migration scripts |
| `slr-api ↔ Gemini` | Structured JSON Schema | `ExpandedQuery` Pydantic v2 model | Passed as `response_schema` to `google-genai` |
| `slr-api` internal seams | Python `Protocol` & AST Union | `slr/app/services/interfaces.py` & `boolean_ast.py` | `QueryExpander`, `AcademicSourceClient`, `BooleanNode` |

**HTTP Endpoints (`/api/v1` + `/health`):**
- `GET /health` → `{status, db_ok}`
- `POST /api/v1/queries/expand` (`ExpandQueryRequest` → `ExpandQueryResponse`)
- `POST /api/v1/queries/validate` (`ValidateQueryRequest` → `ValidateQueryResponse`)
- `POST /api/v1/runs` (`CreateRunRequest` → `CreateRunResponse`, `409` on active duplicate)
- `GET /api/v1/runs`, `GET /api/v1/runs/{run_id}`, `POST /api/v1/runs/{run_id}/cancel`
- `GET /api/v1/papers`, `GET /api/v1/papers/{paper_id}`, `DELETE /api/v1/papers/{paper_id}`, `POST /api/v1/papers/{paper_id}/restore`
- `GET /api/v1/papers/export.csv` *(Phase 2: `export.bibtex`, `export.ris`)*
- All errors return `ErrorResponse { code: string, message: string, details: unknown }`.

---

## Test strategy

Every component defines its tests before implementation; CI runs `mypy --strict`, `tsc --noEmit`, OpenAPI drift check, `pytest`, and `vitest run` as hard build gates. Real external networks are never called in CI (`respx` + fake LLM in Python; MSW in TS). Manual `scripts/smoke_live.py` verifies real OpenAlex / Semantic Scholar APIs on dev.

| Component | Unit Tests | Contract / Integration Tests | Mocked vs Real |
|---|---|---|---|
| `normalize` & `dedup` | `pytest.mark.parametrize` ≥ 15 cases: DOI case/URL/`doi:`/trailing `.`; null abstract/authors/year; `rapidfuzz ≥ 0.95` merge priority; `0.85..0.94` sets `possible_duplicate_of` (Q8); `dedup=false` preserves `UNIQUE(doi)` | DB constraint test against real SQLite verifying `UNIQUE(doi)` ignores `NULL`s | Real in-memory/tmp SQLite; pure functions unmocked |
| `boolean_ast` & `query_expander` | `pytest.mark.parametrize` on 10 sample queries → valid `to_openalex()` & `to_s2()`; unbalanced parens, trailing operators, `>200` chars; `QueryExpander` retries ≤ 2 on invalid syntax | Pydantic schema validation on `ExpandedQuery` | Fake `QueryExpander` / mocked Gemini SDK |
| `openalex` & `semantic_scholar` | `pytest-asyncio` + `respx`: cursor pagination, inverted-index reconstruction, `max_results=null` vs explicit cap (`truncated`), 429 `Retry-After` + 5xx backoff, S2 429/403 skip (Q3) | Fixture payloads checked against OpenAlex/S2 normalized `PaperCandidate` contract | `respx` HTTP mocks in CI; `scripts/smoke_live.py` manual against live APIs |
| `scrape_runner` & `routers` | PRISMA tally math, active-run fingerprint collision, CSV BOM + `= + - @` formula escaping | Real tmp SQLite + Alembic head + FastAPI `TestClient`: 2x identical runs → `n_new=0`; 1 source failing → `status='partial'`; cancel preserves committed rows; delete + restore roundtrip; `ErrorResponse` on 422/404/409; `test_openapi_contract_up_to_date` | Real SQLite DB; `respx` for external HTTP; fake Gemini |
| `slr-web` | Vitest + React Testing Library: debounced query validator disables run button, XSS payload rendered as escaped text (`FR-U3`), modal `Esc` + focus return (`FR-U4`), 4 UI states, no Module 2 links (Q6), `"Nghi trùng"` badge (Q8) | MSW handlers typed against generated `contracts/openapi.json` schema; Playwright happy-path E2E against `docker compose` (`expand → scrape → progress → sort/filter → delete/undo → export CSV → reload`) | MSW in unit/component tests; real `slr-api` + SQLite in Playwright E2E |

---

## Delivery slices

Slices map directly to existing GitHub issues `#1`–`#35` (`#31` closed per Q6), inserting a contract-first split on `M0` so `slr-web` and `slr-api` build in parallel:

- **Slice 0a — Infra & DB Scaffold (`[M0]` `#3`):** `slr/` package, `pyproject.toml` (`mypy --strict`), SQLAlchemy 2.x + Alembic migrations (`search_runs` with `partial`, `papers` with `possible_duplicate_of` & `deleted_at`, `paper_sources` with nullable compact `raw`), `/health`, `Dockerfile` + `docker-compose.yml`. *AC:* container boots, `alembic upgrade head` & `/health` test pass, `mypy --strict` green.
- **Slice 0b — Contract-First Boundary (`[Contract]` unblocker):** Export `contracts/openapi.json` from stubbed FastAPI routers/Pydantic schemas; scaffold `slr-web` (Next.js + Tailwind + strict TS) and generate `schema.d.ts` + typed `openapi-fetch` + Zod client + drift check in CI. *AC:* `tsc --noEmit` & OpenAPI drift check green; `slr-web` can mock every endpoint via MSW.
- **Slice 1 — Normalization & Dedup (`M1`: `#4`, `#5`; Phase 2: `#6`, `#7`):** Pure `normalize.py` & `dedup.py` + ≥ 15 parameterized tests (incl. `possible_duplicate_of` Q8). *AC:* all unit/DB constraint tests pass.
- **Slice 2 — Boolean AST & `QueryExpander` (`M4`: `#10`–`#13`):** AST parser/validator, `to_openalex`/`to_s2`, Gemini `QueryExpander` with ≤ 2 retries. *AC:* 10 sample queries transpile cleanly; validation & retry tests pass.
- **Slice 3 — OpenAlex Client (`M2`: `#8`):** `openalex.py` + `respx` tests + `smoke_live.py` (≥ 20 real papers). *AC:* mock suite green; `needs-verification` logged for live smoke.
- **Slice 4 — Semantic Scholar Client (`M3`: `#9`):** `semantic_scholar.py` + rate queue + 429/403 skip/partial support (Q3) + `respx` tests + `smoke_live.py`. *AC:* mock suite green; `needs-verification` logged for live smoke.
- **Slice 5 — Scrape Runner, API & Export (`M5`: `#14`–`#17`, `#19`–`#24`; Phase 2: `#18`, `#25`):** `scrape_runner.py`, real `/queries`, `/runs`, `/papers`, `/export.csv` endpoints. *AC:* integration tests prove idempotency (`n_new=0`), `partial` status, lock (`409`), soft-delete/undo, PRISMA counts, safe CSV.
- **Slice 6 — Next.js Editorial UI (`M6`: `#26`, `#28`, `#32`, `#33`; Phase 2: `#27`, `#29`, `#30`, `#34`; `#31` closed):** Connect Editorial UI to generated OpenAPI client, server pagination/sort/filter, abstract modal, undo delete, run history, `"Nghi trùng"` badge, a11y, zero Module 2 links. *AC:* Vitest + RTL green against MSW; Playwright E2E green against live `docker compose` (`needs-verification`).
- **Slice 7 — Documentation (`M7`: `#35`):** `README.md`, `docs/api-notes.md`, `docs/decisions.md`.

**Remaining Dependency Chain:**
```text
Slice 0a (M0 Scaffold) ──▶ Slice 0b (OpenAPI Contract + slr-web Stub)
                                  │
        ┌─────────────┬───────────┼───────────┬─────────────┐
        ▼             ▼           ▼           ▼             ▼
     Slice 1       Slice 2     Slice 3     Slice 4       Slice 6 (UI w/ MSW)
    (M1 Dedup)    (M4 AST)   (M2 OpenAlex) (M3 S2)          │
        └─────────────┴───────────┴───────────┘             │
                                  │                         │
                                  ▼                         │
                               Slice 5                      │
                        (M5 Runner + Real API)              │
                                  │                         │
                                  └────────────▶ Slice 6 Live E2E ──▶ Slice 7 (M7 Docs)
```
*Longest chain (3 build links after contract):* `Slice 0b → Slice 1..4 → Slice 5 → Slice 6 Live E2E`. Each edge is real: `Slice 5` wires `normalize/dedup`, `boolean_ast`, and both source clients into `scrape_runner`; `Slice 6 Live E2E` proves browser-to-SQLite persistence after `Slice 5` lands.

---

## Deviations from the default stack

1. **OpenAPI 3.1 (FastAPI + Pydantic v2 → generated TS client) instead of Protobuf/gRPC + `grpc-gateway`:**
   - *Justification:* Module 1 has a single backend service (`slr-api` in Python) serving a single-user Next.js UI over REST/JSON. Introducing a Go `grpc-gateway` sidecar solely to proxy browser REST calls to Python gRPC would add a 3rd language/build lane and an extra container hop for no multi-service gain.
   - *Invariant preserved:* Single contract source of truth (`contracts/openapi.json`), generated TS client (`openapi-typescript` + `openapi-fetch`) + Zod parsing, CI contract-drift gate.
   - *Containment boundary & 10x trigger:* Contained at `/api/v1/*`. When Module 2–4 or multi-user scaling splits PDF parsing/LLM workers into separate services, introduce `.proto` contracts at the inter-service boundary.
2. **SQLite (WAL mode) instead of PostgreSQL:**
   - *Justification:* Required by `module1-srs.md` & Q2 for zero-setup single-researcher local execution.
   - *Containment boundary & 10x trigger:* Contained behind SQLAlchemy 2.x + Alembic. At 10x scale (multi-user concurrent writes), swap `DATABASE_URL` to PostgreSQL and replace `BackgroundTasks` with an external worker queue.

---

## Rejected alternatives

- **Adding a Go `grpc-gateway` / API gateway service in front of Python `slr-api`:** Rejected because it adds a 3rd language and build/CI lane for a 12-endpoint local SQLite modular monolith, violating the "prefer a modular monolith" and "two languages is normal, three needs a reason" guidelines.
- **Keeping static HTML + vanilla JS (`SLR Vibe Studio.html`) or raw `sqlite3` SQL without ORM:** Rejected per **Q1** (Next.js + React + Tailwind + TS gives strict compile-time typing, React auto-escaping, and component scalability for Modules 2–4) and **Q2** (SQLAlchemy 2.x + Alembic provides typed models and clean schema migrations across modules).
