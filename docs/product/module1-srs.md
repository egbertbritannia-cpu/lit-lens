# SRS / PRD: Module 1 — Tìm keyword & Cào metadata (LitLens / SLR Vibe Studio)

**Date:** 2026-12-02  
**Status:** reviewed (Q1–Q8 decided)  
**Owner:** egbertbritannia-cpu  
**Source Spec:** [Đặc tả Module 1 – Tìm keyword & Cào metadata (brief cho agent).md](./Đặc%20tả%20Module%201%20–%20Tìm%20keyword%20&%20Cào%20metadata%20(brief%20cho%20agent).md)  
**GitHub Project:** https://github.com/users/egbertbritannia-cpu/projects/4/views/1  
**Tracker Repo:** https://github.com/egbertbritannia-cpu/lit-lens

---

## 1. Problem

Các nhà nghiên cứu thực hiện tổng quan tài liệu có hệ thống (SLR) hiện phải tự nghĩ từ đồng nghĩa để ghép Boolean query, chạy tìm kiếm rời rạc trên từng cơ sở dữ liệu (OpenAlex, Semantic Scholar), tự chuẩn hóa metadata và lọc trùng DOI thủ công, rồi tự tổng hợp số liệu đầu vào cho giai đoạn Identification của sơ đồ PRISMA. Trong prototype hiện tại (`SLR Vibe Studio (giao diện Editorial).html`), toàn bộ luồng Module 1 mới chỉ là dữ liệu mẫu hard-code trên trình duyệt, chưa gọi API thật, chưa lưu trữ bền vững và chưa tái lập được lịch sử tìm kiếm.

## 2. Target Users

- **Nhà nghiên cứu (Researcher):** Nhập chủ đề, hiệu chỉnh Boolean query do AI gợi ý, cấu hình nguồn/bộ lọc, chạy cào metadata, quản lý danh sách kết quả và xuất dữ liệu.
- **Người rà soát (Reviewer / Co-author):** Kiểm tra danh sách bài báo, đọc abstract/chi tiết, rà các ca nghi trùng, kiểm chứng số liệu Identification cho PRISMA và truy vết nguồn gốc từng bài.

## 3. Success Metrics

| Metric | Baseline | Target |
|--------|----------|--------|
| Tỷ lệ lần chạy cào tạo ra được ≥ 20 bài thật từ OpenAlex / Semantic Scholar | unknown — instrument first (hiện là dữ liệu mẫu hard-code) | 100% truy vấn hợp lệ với API khả dụng |
| Tỷ lệ trùng DOI còn sót trong bảng `papers` sau khi gộp | unknown — instrument first | 0% (`UNIQUE(doi)` đảm bảo ở tầng DB) |
| Sai lệch giữa số liệu tóm tắt (`n_identified_total`, `n_duplicates`, `n_new`, `n_filtered_out`) và dữ liệu thật trong SQLite | unknown — instrument first | 0 (100% tính từ dữ liệu thật) |
| Độ lặp lại khi chạy lại cùng truy vấn (idempotency) | unknown — instrument first | `n_new = 0` ở lần chạy thứ hai |

---

## 4. Review Findings (từ `/product-define review` & `/pm-sprint-delivery`)

Khi đối chiếu đặc tả gốc (mục 1–16) theo hợp đồng `open-sdlc-skills`:

1. **Bổ sung Technical Enablers còn thiếu trong danh sách 29 User Story:**  
   29 story ở mục 16 phủ toàn bộ 53 FR, nhưng chưa có issue riêng cho **M0 (khung dự án, SQLite schema/migration, `/health`)**, **M2/M3 (client OpenAlex & Semantic Scholar kèm `smoke_live.py`)**, và **M7 (README, `docs/api-notes.md`, `docs/decisions.md`)**. Các hạng mục này đã được tách thành issue nền tảng (`[M0]`, `[M2]`, `[M3]`, `[M7]`) để làm blocker rõ ràng cho các story phụ thuộc.
2. **Các quyết định kiến trúc & phạm vi đã chốt (`Decided` — trả lời Q1–Q8 ngày 2026-12-02):**
   - **Q1 (Mục 13.1 — Frontend):** **Chuyển sang Next.js + React + Tailwind + TypeScript** (theo chuẩn `architect/design.md`), giữ bố cục & trải nghiệm tương đương `SLR Vibe Studio (giao diện Editorial).html` nhưng nối API thật.
   - **Q2 (Mục 13.2 — ORM & Migration):** Dùng **SQLAlchemy 2.x + Alembic** để dễ mở rộng sang Module 2–4.
   - **Q3 (Mục 13.3 — Semantic Scholar API Key):** Chưa có API key — cấu hình optional qua `.env`. Tạm thời vẫn chạy cào; nếu gặp chặn API (429/403 sau retry), **ghi nhận lỗi theo nguồn & skip phần bị chặn** (trạng thái `partial`) để khi bổ sung API key có thể chạy lại/lấy bù không trùng nhờ cơ chế idempotent.
   - **Q4 (Mục 13.4 — Giới hạn bài & `raw` JSON):** **Cào tất cả kết quả hiển thị** (mặc định không cắt cứng ở 200; `max_results` là tùy chọn cấu hình được khi người dùng muốn giới hạn). Lưu `paper_sources.raw` ở dạng rút gọn/nullable (cần cấu hình guard phân trang an toàn và báo tiến độ).
   - **Q5 (Mục 13.5 — Ngôn ngữ truy vấn):** Để **Could / Phase sau** (`FR-Q7`); MVP tập trung từ khóa & Boolean tiếng Anh.
   - **Q6 (Mục 13.6 — Lối đi sang Module 2 `FR-P9`):** **Ẩn hoàn toàn lối sang Module 2 trong Module 1** (`US-24` được cắt khỏi bản giao Module 1).
   - **Q7 (Mâu thuẫn trạng thái run giữa mục 4 và mục 6.4):** Thêm `partial` vào enum `search_runs.status`: `queued | running | done | partial | failed | cancelled`.
   - **Q8 (Hiển thị ca nghi trùng `FR-D6`):** Gắn cờ `possible_duplicate_of` và hiển thị badge cảnh báo **"Nghi trùng"** trong bảng/chi tiết; thao tác gộp thủ công để phase sau.
3. **Phân tách đường găng (Critical Path) & Gating kiểm chứng (`needs-verification`):**
   - Toàn bộ các story giao diện (M6) và client API thật (`smoke_live.py` ở M2/M3) được gắn `needs-verification` kèm bước `**Verify on dev:**` và ghi nhận thành dòng trên Release Verification Ticket để kiểm chứng theo lô sau khi triển khai, không chặn merge của từng PR có CI xanh.

---

## 5. MVP Scope — Core Journey & Delivery Slices

**Core Journey (Phase 1 / P0 — Make the flow work):**  
Nhà nghiên cứu nhập từ khóa → AI sinh Boolean query (`QueryExpander` + AST kiểm tra cú pháp) → người dùng duyệt/sửa query → chọn OpenAlex và/hoặc Semantic Scholar + bộ lọc → bấm Cào (`POST /runs`) → theo dõi tiến độ chạy nền → hệ thống chuẩn hóa, loại trùng DOI, lưu SQLite kèm số liệu PRISMA → người dùng xem bảng phân trang/sắp xếp/chi tiết abstract và xuất CSV an toàn.

### Delivery Slices (Milestones M0–M7)

| Milestone | Scope | Priority | Stories / Issues |
|---|---|---|---|
| **M0 – Khung dự án** | Cấu trúc `slr/`, `.env.example`, DB SQLite + migration, `/health`, `pytest` harness | P0 | `[M0]` |
| **M1 – Chuẩn hóa & Loại trùng** | `normalize.py`, `dedup.py`, unit tests bảng ≥ 15 ca | P0 (M), P1 (S) | `US-12` (P0), `US-13` (P0), `US-14` (P1), `US-15` (P1) |
| **M2 – Client OpenAlex** | `openalex.py`, cursor pagination, inverted index, `respx` tests + `smoke_live.py` | P0 | `[M2]` |
| **M3 – Client Semantic Scholar** | `semantic_scholar.py`, rate queue, 429/5xx retry + `Retry-After`, `smoke_live.py` | P0 | `[M3]` |
| **M4 – Boolean AST & QueryExpander** | Input validation, Gemini structured output, validator, AST `to_openalex`/`to_s2` | P0 (M), P2 (C) | `US-01`, `US-02`, `US-03`, `US-04` |
| **M5 – Điều phối Job, Lưu trữ & Export API** | `scrape_runner.py`, SQLite logging, endpoints `/runs`, `/papers`, export CSV/BibTeX | P0 (M), P1 (S), P2 (C) | `US-05`–`US-11`, `US-16`–`US-18`, `US-25`, `US-26` |
| **M6 – Giao diện & Trạng thái UI** | Nối frontend, bảng phân trang/sắp xếp/lọc, abstract modal, hoàn tác, lịch sử, a11y, XSS escape | P0 (M), P1 (S), P2 (C) | `US-19`–`US-24`, `US-27`–`US-29` |
| **M7 – Hoàn thiện tài liệu** | `README.md`, `docs/api-notes.md`, `docs/decisions.md` | P1 | `[M7]` |

---

## 6. Traceability Matrix (53 FRs → 29 User Stories → GitHub Priority/Size)

| Story | Title | FR IDs | MoSCoW | GitHub Priority | Size | Milestone |
|---|---|---|---|---|---|---|
| `[M0]` | Khung dự án, cấu hình env, SQLite & `/health` | — (Infra) | M | P0 | M | M0 |
| `US-01` | Nhập chủ đề nghiên cứu | FR-Q1 | M | P0 | S | M4 |
| `US-02` | AI gợi ý Boolean query | FR-Q2, Q5, Q7 | M (Q5:S, Q7:C) | P0 | M | M4 |
| `US-03` | Chỉnh sửa và kiểm tra query | FR-Q3, Q4 | M | P0 | M | M4 |
| `US-04` | Query chạy đúng trên từng nguồn (AST) | FR-Q6 | M | P0 | L | M4 |
| `US-05` | Chọn nguồn dữ liệu | FR-F1, F6 | M (F6:S) | P0 | S | M5 |
| `US-06` | Đặt bộ lọc | FR-F2, F3, F4 | M (F4:S) | P0 | M | M5 |
| `US-07` | Giới hạn số bài mỗi lần chạy | FR-F5, J9 | M | P0 | S | M5 |
| `US-08` | Bắt đầu cào và xem tiến độ | FR-J1, J2, J8 | M (J8:S) | P0 | L | M5 |
| `US-09` | Hủy lần chạy | FR-J3 | S | P1 | S | M5 |
| `US-10` | Chịu được lỗi nguồn | FR-J4, J5 | M | P0 | M | M5 |
| `US-11` | Chạy lại an toàn (idempotent & lock) | FR-J6, J7 | M (J7:S) | P0 | M | M5 |
| `US-12` | Dữ liệu thống nhất giữa các nguồn | FR-D2, D3, D9 | M | P0 | M | M1 |
| `US-13` | Loại trùng theo DOI | FR-D1, D4, D7 | M | P0 | M | M1 |
| `US-14` | Phát hiện trùng khi thiếu DOI | FR-D5, D6 | S | P1 | M | M1 |
| `US-15` | Tắt loại trùng khi cần | FR-D8 | S | P1 | S | M1 |
| `[M2]` | Client OpenAlex & `smoke_live.py` | FR-D2, D3, F5, J5, L5 | M | P0 | L | M2 |
| `[M3]` | Client Semantic Scholar & `smoke_live.py` | FR-D2, F5, J5, L5 | M | P0 | L | M3 |
| `US-16` | Lưu để tái lập | FR-L1, L2, L4, L5 | M (L5:S) | P0 | M | M5 |
| `US-17` | Số liệu cho sơ đồ PRISMA | FR-L3, P8 | M | P0 | M | M5 |
| `US-18` | Dữ liệu không mất khi restart | FR-L6 | M | P0 | S | M5 |
| `US-19` | Xem và sắp xếp kết quả | FR-P1, P2, P3 | M | P0 | M | M6 |
| `US-20` | Tìm và lọc trong kết quả | FR-P4 | S | P1 | M | M6 |
| `US-21` | Đọc abstract | FR-P5 | M | P0 | S | M6 |
| `US-22` | Xóa và hoàn tác | FR-P6 | S | P1 | M | M6 |
| `US-23` | Lịch sử tìm kiếm | FR-P7 | S | P1 | M | M6 |
| `US-24` | Chuyển sang bước tải PDF *(Out of scope Module 1 — Q6)* | FR-P9 | C (Cut) | Closed / Out of scope | S | M6 |
| `US-25` | Xuất CSV an toàn | FR-X1, X2 | S / M | P0 | S | M5 |
| `US-26` | Xuất BibTeX hoặc RIS | FR-X3 | C | P2 | M | M5 |
| `US-27` | Luôn biết hệ thống đang ở trạng thái nào | FR-U1, U2 | M | P0 | M | M6 |
| `US-28` | Hiển thị an toàn (XSS escape) | FR-U3 | M | P0 | S | M6 |
| `US-29` | Dùng được bằng bàn phím và screen reader | FR-U4 | S | P1 | S | M6 |
| `[M7]` | Hoàn thiện tài liệu (`README`, `api-notes`, `decisions`) | — (Docs) | S | P1 | S | M7 |

---

## 7. Out of Scope (Giữ nguyên cắt giảm)

- Truy cập Google Scholar thật (SerpApi / proxy / scraping) — chỉ hiển thị trạng thái vô hiệu kèm giải thích (`FR-F6`).
- Tải PDF tự động, bóc tách JSON, phân tích Gap (thuộc Module 2–4) và **lối chuyển sang Module 2 (`US-24` / `FR-P9`)** — ẩn hoàn toàn trong Module 1 theo quyết định Q6.
- Đăng nhập, phân quyền nhiều người dùng, triển khai production multi-tenant.
- Yêu cầu phi chức năng (benchmark hiệu năng tải cao, hardening production) — sẽ tách thành NFR riêng nếu cần.
