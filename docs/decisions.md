# Architectural & Product Decisions (`Q1–Q8`, `D1–D6`)

## Module 1 Decisions (`Q1–Q8`, 2026-12-02)
- **Q1 (Frontend):** Next.js 15 App Router + React 19 + Tailwind CSS + strict TypeScript (`slr-web`) matching the Editorial aesthetic of `LitLens.html`, consuming `contracts/openapi.json` via `openapi-fetch` + Zod.
- **Q2 (ORM & Migration):** SQLAlchemy 2.x + Alembic against SQLite (`WAL`, `foreign_keys=ON`, `busy_timeout=5000`).
- **Q3 (Semantic Scholar API Key & Rate Blocking):** `SEMANTIC_SCHOLAR_API_KEY` is optional. If S2 returns HTTP `429`/`403` after retries, `SemanticScholarClient` raises `SourceBlockedError`; `ScrapeRunner` records `source_errors["semantic_scholar"]`, preserves OpenAlex papers, and marks the run `partial`. Re-running after adding a key idempotently backfills missing S2 records.
- **Q4 (Result Limits & Raw JSON):** `max_results` defaults to `NULL` (fetch all results up to `SCRAPE_HARD_SAFETY_CAP=10000`, marked `truncated=true` if capped). `paper_sources.raw` is nullable and omitted when `STORE_RAW_JSON=false`.
- **Q5 (Language):** MVP targets English keywords and Boolean queries (`language="en"`).
- **Q6 (Full 5-Module MVP Scope):** Evolved from Module-1-only cut to Full 5-Module MVP (Modules 0–4) with Screening gate (`Include/Exclude`) controlling entry to Module 2.
- **Q7 (Run Status Enum):** `search_runs.status` is `queued | running | done | partial | failed | cancelled`.
- **Q8 (Uncertain Duplicates):** Title similarity `0.85 <= ratio < 0.95` (within `±1` year) is NOT auto-merged; inserted with `possible_duplicate_of` and `duplicate_similarity` and rendered with a `"Nghi trùng"` badge.

## Client Design Choice (Task 6)
- **Semantic Scholar `/paper/search/bulk` vs `/paper/search`:** Selected `/graph/v1/paper/search/bulk` because `/paper/search` caps at 1,000 results and ignores Boolean operators, whereas `/bulk` natively supports Boolean syntax (`+`, `|`, `-`, `(...)`, `"..."`) and stateless continuation `token` pagination.

## 5-Module MVP Defaults (`D1–D6`)
- **D1 (`duplicate_project`):** Copies configuration AND papers/runs/PDFs into an isolated `/data/projects/{new_id}/pdfs/` directory by default (`include_papers=true`).
- **D2 (Unpaywall Email):** When `UNPAYWALL_EMAIL` and `OPENALEX_EMAIL` are both unset, Unpaywall lookup is skipped gracefully; Module 2 still downloads direct `oa_url` links and supports manual `.pdf` uploads.
- **D3 (PRISMA Identification):** `search_runs` tracks `n_duplicates` (intra-run/cross-source merges) separately from `n_existing_skipped` (already present in project on re-runs). PRISMA Module 4 computes `unique_records_screened` from active `papers` (`COUNT(papers)`) so `unique == pending + excluded + included` always holds.
- **D4 (Schema Changes After Extraction):** Editing `project.extraction_schema` preserves existing `extracted` papers without wiping data, storing `extraction_schema_hash` on each paper so UI displays a `"Schema đã đổi"` badge when hashes differ.
- **D5 (PDF Text Limit & Concurrency):** `pymupdf4llm` Markdown output is truncated at `MAX_EXTRACTION_CHARS=120000` (`truncated_for_llm=true`), and batch Gemini extraction runs sequentially to respect free-tier RPM limits.
- **D6 (GitHub Issue Sync):** Per user instruction, implementation proceeds directly without creating or modifying GitHub issues.
