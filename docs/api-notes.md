# External API Notes (LitLens)

Last verified: 2026-12-02

## 1. OpenAlex Works API
- **Base URL:** `https://api.openalex.org/works`
- **Pagination:** Cursor pagination via `cursor=*` on page 1, then `cursor={meta.next_cursor}` until `next_cursor` is `null`. `per-page` up to `200`.
- **Polite Pool:** Pass `mailto={OPENALEX_EMAIL}` in query params (when configured in `.env`).
- **Search & Filters:**
  - `search`: Supports Boolean operators `AND`, `OR`, `NOT`, parentheses `(...)`, and double-quoted phrases `"..."` (`to_openalex(ast)`).
  - `filter`: Comma-separated filters: `publication_year:{from}-{to}` (or `>{from-1}` / `<{to+1}`), `cited_by_count:>{min-1}`, `is_oa:true`.
  - `select`: `id,doi,title,display_name,publication_year,cited_by_count,authorships,primary_location,open_access,best_oa_location,abstract_inverted_index`.
- **Abstract & OA PDF:**
  - `abstract_inverted_index` is `{token: [positions...]}` and must be reconstructed by sorting `(position, token)`.
  - `best_oa_location.pdf_url` provides the direct OA PDF URL when available (fallback: `open_access.oa_url`).

## 2. Semantic Scholar Academic Graph API
- **Endpoint:** `GET https://api.semanticscholar.org/graph/v1/paper/search/bulk`
- **Auth Header:** Optional `x-api-key: {SEMANTIC_SCHOLAR_API_KEY}`.
- **Rate Limits:**
  - With introductory API key: 1 request/second (RPS) shared across endpoints; client paces requests at `>= 1.05s` intervals.
  - Without API key: shared public pool; subject to HTTP `429`/`403` throttling. Per **Q3**, exhausted 429/403 raises `SourceBlockedError` so the run finishes as `partial` without discarding OpenAlex results.
- **Query & Pagination:**
  - `query`: Boolean syntax `+` (AND), `|` (OR), `-` (NOT), `(...)`, `"..."` (`to_s2(ast)`).
  - Continuation pagination via `token` response field (`?token=...`) up to 1,000 items per page.
  - `fields`: `paperId,externalIds,title,abstract,year,citationCount,isOpenAccess,openAccessPdf,venue,authors`.
  - Filters: `year`, `minCitationCount`, `openAccessPdf`.

## 3. Unpaywall REST API (Module 2)
- **Endpoint:** `GET https://api.unpaywall.org/v2/{doi}?email={email}`
- **Auth Requirement:** `email` query parameter is mandatory per Unpaywall terms. If neither `UNPAYWALL_EMAIL` nor `OPENALEX_EMAIL` is set, LitLens skips Unpaywall lookup (D2) and relies on `oa_url` / manual upload.
- **PDF Resolution:** Checks `best_oa_location.url_for_pdf`, then `oa_locations[].url_for_pdf`.

## 4. Google Gemini API (Modules 1 & 3)
- **SDK:** `google-genai` (`gemini-2.5-flash`).
- **Usage:** Structured JSON output (`response_mime_type="application/json"`, `response_schema=...`) for Boolean query expansion (`ExpandQueryResponse`) and dynamic Pydantic model extraction (`build_dynamic_pydantic_model(project.extraction_schema)`).
