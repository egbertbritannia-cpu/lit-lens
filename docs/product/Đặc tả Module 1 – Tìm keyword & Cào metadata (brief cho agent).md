# Đặc tả Module 1: Tìm keyword & Cào metadata

*Brief để giao cho coding agent. Dùng theo thứ tự các phần; mục 12 là prompt dán sẵn.*

## 1. Mục tiêu và phạm vi

**Mục tiêu:** từ một chủ đề nghiên cứu, hệ thống sinh truy vấn Boolean (có AI hỗ trợ), gọi API học thuật thật, lọc, loại trùng, lưu vào SQLite và ghi lại nhật ký tìm kiếm đủ để tái lập (phục vụ PRISMA sau này).

**Trong phạm vi (MVP):**

- Nhập từ khóa → AI mở rộng thành Boolean query, người dùng sửa được.
- Cào từ **OpenAlex** và **Semantic Scholar** (hai nguồn có API chính thức).
- Bộ lọc: năm, số trích dẫn tối thiểu, chỉ Open Access (tùy chọn).
- Loại trùng theo DOI, có phương án dự phòng khi thiếu DOI.
- Lưu bài báo + nhật ký mỗi lần tìm (search run).
- Giao diện bảng kết quả: sắp xếp, lọc, phân trang, xem abstract, xóa.

**Ngoài phạm vi (ghi rõ để agent không tự làm):**

- Google Scholar (chặn bot; chỉ để chỗ cắm SerpApi, chưa triển khai).
- Tải PDF, bóc tách JSON, phân tích Gap (các module sau).
- Đăng nhập, nhiều người dùng, triển khai production.

## 2. Nguyên tắc làm việc cho agent

1. **Không bịa API.** Trước khi viết client cho OpenAlex hoặc Semantic Scholar, đọc tài liệu hiện hành của chúng và ghi lại endpoint, tham số, giới hạn tốc độ vào `docs/api-notes.md`. Nếu không truy cập được tài liệu, dừng và hỏi.
2. **Làm theo milestone** (mục 11). Mỗi milestone phải có test xanh trước khi sang bước tiếp.
3. **Không gọi mạng thật trong test.** Dùng mock HTTP; chỉ có một script riêng `scripts/smoke_live.py` gọi API thật, chạy tay.
4. **Không hard-code kết quả demo.** Mọi con số hiển thị (tìm thấy, trùng, mới) phải tính từ dữ liệu thật của lần chạy.
5. **Khóa API và email chỉ nằm trong biến môi trường** (`.env`, có `.env.example`). Không commit.
6. **Khi gặp điều chưa rõ trong đặc tả, ghi giả định vào `docs/decisions.md` rồi tiếp tục**, không tự mở rộng phạm vi.

## 3. Tech stack và cấu trúc thư mục

- Backend: Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.x (hoặc `sqlite3` thuần nếu muốn gọn), `httpx` (async), `tenacity` (retry), Alembic (migration).
- LLM: Gemini qua SDK chính thức, dùng structured output với schema Pydantic. Đặt sau một interface `QueryExpander` để thay model được.
- Frontend: giữ giao diện hiện có (HTML + Tailwind + JS) nhưng gọi API thật thay cho dữ liệu mẫu; hoặc chuyển sang React/Vite nếu bạn muốn (xem mục 13).
- Test: `pytest`, `pytest-asyncio`, `respx` (mock httpx).

```
slr/
  app/
    main.py
    config.py              # đọc env
    db.py                  # engine, session
    models.py              # bảng SQLite
    schemas.py             # Pydantic request/response
    services/
      query_expander.py    # Gemini -> Boolean
      openalex.py          # client + chuẩn hóa
      semantic_scholar.py  # client + chuẩn hóa
      normalize.py         # DOI, tiêu đề, tác giả
      dedup.py
      scrape_runner.py     # điều phối job
    routers/
      queries.py  papers.py  runs.py
  tests/
  scripts/smoke_live.py
  docs/api-notes.md  docs/decisions.md
  .env.example
```

## 4. Mô hình dữ liệu (SQLite)

**`search_runs`** – mỗi lần bấm "Cào" là một dòng, dùng làm nhật ký tái lập.

- `id`, `created_at`, `finished_at`, `status` (`queued|running|done|failed|cancelled`)
- `keyword`, `boolean_query` (bản gốc người dùng gửi), `sources` (JSON), `year_from`, `year_to`, `min_citations`, `only_open_access`
- Số liệu: `n_identified_total`, `n_by_source` (JSON), `n_duplicates`, `n_new`, `n_filtered_out`
- `error` (nếu có), `api_versions` (JSON ghi tên/phiên bản nguồn)

**`papers`**

- `id`, `doi` (đã chuẩn hóa, nullable, unique khi có), `title`, `title_norm` (để so khớp), `year`, `authors` (JSON), `venue`, `abstract`, `citations`
- `is_open_access` (bool), `oa_url` (nullable)
- `status` mặc định `metadata_only` (các module sau cập nhật)
- `pdf_path`, `extracted_json` (để trống, thuộc module sau)
- `created_at`, `first_run_id`

**`paper_sources`** – một bài có thể đến từ nhiều nguồn.

- `paper_id`, `source` (`openalex|semantic_scholar`), `source_id`, `run_id`, `raw` (JSON gốc, tùy chọn, có thể cắt bớt)

**Ràng buộc:** `UNIQUE(doi)` (bỏ qua NULL); chỉ mục trên `title_norm`, `year`, `citations`.

## 5. Chuẩn hóa và loại trùng

**Chuẩn hóa DOI:** chữ thường, bỏ tiền tố `https://doi.org/`, `http://dx.doi.org/`, `doi:`, bỏ khoảng trắng và dấu chấm cuối.

**Quy tắc loại trùng (theo thứ tự):**

1. Trùng DOI đã chuẩn hóa → coi là cùng bài.
2. Không có DOI ở một phía → so `title_norm` (chữ thường, bỏ dấu câu, gộp khoảng trắng) kèm cùng năm (±1) và độ tương đồng tiêu đề ≥ 0,95 (dùng `rapidfuzz`).
3. Không chắc chắn → **không gộp**, nhưng gắn cờ `possible_duplicate_of` để người dùng xem. Ưu tiên giữ nhầm hơn là xóa nhầm.

**Khi gộp:** giữ bản có abstract dài hơn, lấy `citations` lớn hơn, ưu tiên `oa_url` còn trống; ghi thêm dòng vào `paper_sources`.

Có cờ `dedup` trong request; nếu tắt, vẫn phải bảo toàn ràng buộc unique của DOI (chỉ cho phép bài không có DOI trùng tiêu đề).

## 6. Các dịch vụ

### 6.1 Mở rộng truy vấn (`QueryExpander`)

- Đầu vào: từ khóa tự do, ngôn ngữ. Đầu ra (Pydantic): `boolean_query` (chuỗi), `concept_groups` (danh sách nhóm đồng nghĩa), `notes`.
- Prompt yêu cầu: dùng ngoặc kép cho cụm từ, AND/OR/NOT viết hoa, mỗi nhóm khái niệm là một khối OR, tối đa khoảng 4 nhóm.
- Có **bộ kiểm tra cú pháp** (ngoặc cân bằng, không toán tử thừa) trước khi trả về; nếu sai, thử lại tối đa 2 lần rồi trả lỗi rõ ràng.
- Người dùng sửa được query; query gửi đi là query người dùng đã duyệt.

### 6.2 Client OpenAlex

- Endpoint chính là `works`; dùng tham số tìm kiếm và `filter` cho năm, số trích dẫn, open access. **Xác minh cú pháp chính xác trong tài liệu hiện hành.**
- Phân trang bằng cursor, giới hạn số bài tối đa mỗi lần chạy (mặc định 200, cấu hình được).
- Gửi email trong cấu hình ("polite pool") nếu tài liệu khuyến nghị.
- Abstract thường ở dạng "inverted index": cần hàm dựng lại thành văn bản.
- Chuẩn hóa về schema nội bộ: DOI, tiêu đề, tác giả, năm, trích dẫn, trạng thái OA, `oa_url`.

### 6.3 Client Semantic Scholar

- Dùng Graph API; chỉ định rõ các trường cần lấy (tiêu đề, năm, tác giả, DOI trong `externalIds`, số trích dẫn, abstract, thông tin open access).
- Khóa API tùy chọn qua header; không có khóa thì giới hạn tốc độ thấp hơn nhiều → client phải có hàng đợi tốc độ và xử lý HTTP 429.
- Nếu endpoint tìm kiếm thường giới hạn số kết quả, cân nhắc endpoint bulk; ghi quyết định vào `docs/decisions.md`.
- **Cú pháp Boolean của Semantic Scholar khác OpenAlex**: viết bộ chuyển đổi `to_openalex(query)` và `to_s2(query)` từ một cây cú pháp chung (AST), không dùng thay chuỗi thô.

### 6.4 Hạ tầng gọi HTTP

- Timeout rõ ràng (ví dụ 20 giây), retry có backoff + jitter cho 429/5xx, tôn trọng `Retry-After`.
- Một nguồn lỗi **không làm hỏng cả lần chạy**: ghi lỗi theo nguồn, các nguồn còn lại tiếp tục, trạng thái cuối là `done` kèm cảnh báo (hoặc `partial`).

## 7. Điều phối lần cào (job)

1. `POST /runs` tạo `search_run` trạng thái `queued`, trả `run_id` ngay.
2. Chạy nền (FastAPI `BackgroundTasks` là đủ cho MVP) với quy trình: gọi từng nguồn → chuẩn hóa → lọc → loại trùng → ghi DB trong một transaction cho mỗi lô.
3. Cập nhật tiến độ (`progress`: nguồn đang chạy, số bài đã lấy) để giao diện hỏi lại bằng `GET /runs/{id}` mỗi 1–2 giây.
4. Hỗ trợ hủy (`POST /runs/{id}/cancel`).
5. **Idempotent:** chạy lại cùng truy vấn không tạo bài trùng.
6. Kết thúc: tính các số liệu (`identified`, `duplicates`, `new`, `filtered_out`) từ dữ liệu thật. Các số này là đầu vào cho sơ đồ PRISMA ở giai đoạn Identification.

## 8. API (hợp đồng giữa frontend và backend)

- `POST /queries/expand` – body `{keyword, language}` → `{boolean_query, concept_groups, notes}`.
- `POST /queries/validate` – body `{boolean_query}` → `{valid, errors[]}`.
- `POST /runs` – body `{keyword, boolean_query, sources[], year_from, year_to, min_citations, only_open_access, dedup, max_results}` → `{run_id}`.
- `GET /runs/{id}` – trạng thái, tiến độ, số liệu, lỗi theo nguồn.
- `GET /runs` – lịch sử các lần chạy.
- `GET /papers?search=&year_from=&year_to=&source=&oa=&sort=&order=&page=&page_size=` – phân trang.
- `GET /papers/{id}` – chi tiết gồm abstract.
- `DELETE /papers/{id}` – xóa; trả về để giao diện có thể "Hoàn tác".
- `GET /papers/export.csv` – xuất danh sách (có chống CSV formula injection: ô bắt đầu bằng `= + - @` thì thêm dấu nháy đơn phía trước).

Tất cả lỗi trả JSON thống nhất `{code, message, details}`. Dùng Pydantic để kiểm tra đầu vào (năm hợp lệ, `year_from ≤ year_to`, `sources` không rỗng).

## 9. Giao diện (frontend)

**Giữ nguyên bố cục hiện có**, thay phần mô phỏng bằng gọi API:

- Ô từ khóa + nút "AI Mở rộng Query" → gọi `/queries/expand`, hiển thị kết quả vào ô Boolean (có thể sửa), báo lỗi cú pháp ngay khi gõ (debounce gọi `/queries/validate`).
- Chọn nguồn (OpenAlex, Semantic Scholar; Google Scholar hiển thị vô hiệu hóa kèm giải thích).
- Bộ lọc năm, trích dẫn, OA; ô loại trùng.
- Nút "Cào Metadata" → tạo run, hiện thanh tiến độ và nút Hủy; khi xong hiện tóm tắt với số liệu thật.
- Bảng kết quả: sắp xếp theo cột, tìm trong bảng, phân trang, lọc theo nguồn/OA, xem abstract, xóa có thể hoàn tác.
- Có **panel "Lịch sử tìm kiếm"** liệt kê các run (truy vấn, thời gian, số liệu) và cho chạy lại.
- Đủ bốn trạng thái cho mọi khối: đang tải, rỗng, lỗi (kèm nút thử lại), thành công.
- Escape mọi chuỗi đưa vào HTML (tiêu đề, tác giả, abstract đều là dữ liệu bên ngoài, không tin cậy).
- Truy cập được: nhãn cho nút chỉ có biểu tượng, modal đóng bằng Esc và trả focus, độ tương phản đủ.

## 10. Các trường hợp biên phải xử lý

- Bài không có DOI, không có abstract, không có tác giả, năm null.
- DOI viết hoa/thường khác nhau, có tiền tố URL.
- API trả rỗng, trả lỗi 429/5xx, timeout, JSON sai định dạng.
- Truy vấn quá dài hoặc cú pháp Boolean sai.
- Hai lần chạy đồng thời cùng truy vấn.
- Số kết quả vượt `max_results` (cắt và báo rõ "đã cắt").
- Tiêu đề chứa ký tự đặc biệt/HTML.
- Người dùng đóng tab giữa chừng (job vẫn kết thúc, mở lại thấy trạng thái đúng).

## 11. Milestone và tiêu chí nghiệm thu

**M0 – Khung dự án.** Cấu trúc thư mục, cấu hình env, DB + migration, `/health`. *Nghiệm thu:* chạy được, test mẫu xanh.

**M1 – Chuẩn hóa và loại trùng.** `normalize.py`, `dedup.py` kèm bộ test bảng (ít nhất 15 ca DOI/tiêu đề, gồm ca không có DOI). *Nghiệm thu:* test xanh, không gộp nhầm ở ca nghi ngờ.

**M2 – Client OpenAlex.** Gọi, phân trang, dựng lại abstract, chuẩn hóa, xử lý lỗi. Test bằng mock. *Nghiệm thu:* `smoke_live.py` lấy được ≥ 20 bài thật cho một truy vấn mẫu.

**M3 – Client Semantic Scholar.** Tương tự, có hàng đợi tốc độ và xử lý 429. *Nghiệm thu:* như M2.

**M4 – Bộ chuyển Boolean và `QueryExpander`.** AST chung → hai cú pháp; Gemini structured output; kiểm tra cú pháp. *Nghiệm thu:* 10 truy vấn mẫu cho ra query hợp lệ ở cả hai nguồn.

**M5 – Điều phối job và API.** `scrape_runner`, các endpoint mục 8, tiến độ, hủy, idempotent. *Nghiệm thu:* test tích hợp với mock: chạy 2 lần liên tiếp, lần hai `n_new = 0`; một nguồn lỗi vẫn ra `partial`.

**M6 – Giao diện.** Nối frontend theo mục 9. *Nghiệm thu:* chạy tay theo kịch bản: mở rộng query → cào → xem tiến độ → xem kết quả → lọc/sắp xếp → xóa và hoàn tác → xuất CSV → tải lại trang vẫn còn dữ liệu.

**M7 – Hoàn thiện.** README (cách chạy, biến môi trường, giới hạn đã biết), `docs/api-notes.md`, `docs/decisions.md`.

**Tiêu chí chung:** `pytest` xanh; không có khóa/email trong repo; không còn dữ liệu mẫu hard-code; mọi con số hiển thị tính từ dữ liệu thật.

## 12. Prompt dán sẵn cho agent

```
Bạn là kỹ sư phần mềm làm Module 1 của công cụ hỗ trợ tổng quan tài liệu
có hệ thống (SLR): tìm keyword và cào metadata.

Đọc kỹ file đặc tả đính kèm (Đặc tả Module 1) và làm đúng theo đó.

Quy tắc bắt buộc:
- Làm tuần tự từ M0 đến M7. Sau mỗi milestone: chạy test, tóm tắt
  những gì đã làm, những gì chưa chắc chắn, rồi DỪNG và chờ tôi xác nhận
  trước khi sang milestone tiếp theo.
- Không tự bịa endpoint hay tham số của OpenAlex/Semantic Scholar. Đọc
  tài liệu hiện hành, ghi vào docs/api-notes.md. Nếu không truy cập được
  tài liệu, hỏi tôi.
- Test không được gọi mạng thật; dùng respx để mock.
- Không hard-code kết quả demo; mọi số liệu tính từ dữ liệu thật.
- Không đưa khóa API hoặc email vào code; dùng biến môi trường.
- Không làm những thứ ngoài phạm vi (Google Scholar, tải PDF, bóc tách JSON).
- Khi gặp điểm chưa rõ, ghi giả định vào docs/decisions.md rồi tiếp tục,
  trừ khi nó ảnh hưởng lớn tới thiết kế thì hỏi tôi.

Bắt đầu với M0. Trước khi viết code, hãy đưa ra kế hoạch ngắn (cấu trúc
thư mục, thư viện sẽ dùng, rủi ro bạn thấy) để tôi duyệt.
```

## 13. Những điều bạn cần quyết định trước khi giao việc

1. **Frontend:** giữ HTML thuần hiện tại, hay chuyển sang React/Vite? (HTML thuần nhanh hơn; React dễ mở rộng khi có 4 module.)
2. **ORM:** SQLAlchemy + Alembic, hay SQLite thuần cho gọn?
3. **Có khóa Semantic Scholar không?** Không có khóa thì tốc độ chậm và hay bị 429.
4. **Giới hạn số bài mỗi lần chạy** (mặc định đề xuất 200) và có cần lưu `raw` JSON gốc hay không.
5. **Ngôn ngữ truy vấn:** chỉ tiếng Anh, hay cho phép nhập tiếng Việt rồi AI dịch sang Boolean tiếng Anh?
6. **Có thêm bước sàng lọc (screening) ngay sau Module 1 không?** Nên có, vì đó là chỗ lấy số liệu cho sơ đồ PRISMA; đặc tả này đã chừa sẵn các số liệu cần thiết.

## 14. Gợi ý cách làm việc với agent

- Giao **từng milestone một**, đừng giao cả đặc tả một lần: agent dễ lạc hướng khi việc quá lớn.
- Sau mỗi milestone, yêu cầu agent liệt kê *những điều nó chưa kiểm chứng được* (ví dụ chưa gọi API thật), và tự chạy `smoke_live.py` ở M2/M3.
- Nếu agent đưa ra con số hoặc hành vi API mà bạn không chắc, bảo nó trích đúng đoạn tài liệu làm căn cứ.
- Giữ file đặc tả này trong repo (`docs/spec-module1.md`) và cập nhật khi quyết định thay đổi, để các module sau dùng cùng một nguồn sự thật.

## 15. Yêu cầu chức năng (FRs)

*Rút ra từ các mục 1–10. Ưu tiên theo MoSCoW: **M** = bắt buộc cho MVP, **S** = nên có, **C** = có thể làm sau. Cột cuối chỉ mục đặc tả nguồn.*

### 15.1 Truy vấn (FR-Q)

| ID | Yêu cầu | Ưu tiên | Mục |
| --- | --- | --- | --- |
| FR-Q1 | Hệ thống cho nhập từ khóa tự do (không rỗng, tối đa 200 ký tự). | M | 1, 9 |
| FR-Q2 | Hệ thống sinh Boolean query từ từ khóa bằng AI, trả về chuỗi query và các nhóm khái niệm. | M | 6.1 |
| FR-Q3 | Hệ thống hiển thị query để người dùng sửa tay; query dùng để cào luôn là bản người dùng đã duyệt. | M | 6.1 |
| FR-Q4 | Hệ thống kiểm tra cú pháp Boolean (ngoặc cân bằng, toán tử hợp lệ) và báo lỗi cụ thể khi người dùng gõ. | M | 6.1, 8 |
| FR-Q5 | Nếu AI sinh query sai cú pháp, hệ thống tự thử lại tối đa 2 lần rồi báo lỗi rõ ràng. | S | 6.1 |
| FR-Q6 | Hệ thống chuyển một query chung sang cú pháp riêng của từng nguồn (OpenAlex, Semantic Scholar). | M | 6.3 |
| FR-Q7 | Hệ thống nhận từ khóa tiếng Việt và dịch sang Boolean tiếng Anh. | C | 13 |

### 15.2 Nguồn và bộ lọc (FR-F)

| ID | Yêu cầu | Ưu tiên | Mục |
| --- | --- | --- | --- |
| FR-F1 | Người dùng chọn một hoặc nhiều nguồn (OpenAlex, Semantic Scholar); không chọn nguồn nào thì không cho chạy. | M | 1, 8 |
| FR-F2 | Người dùng lọc theo khoảng năm; hệ thống từ chối khi năm bắt đầu lớn hơn năm kết thúc. | M | 8 |
| FR-F3 | Người dùng đặt số trích dẫn tối thiểu (số nguyên không âm). | M | 1 |
| FR-F4 | Người dùng có thể chỉ lấy bài Open Access. | S | 1 |
| FR-F5 | Hệ thống giới hạn số bài tối đa mỗi lần chạy (mặc định 200, cấu hình được). | M | 6.2, 13 |
| FR-F6 | Google Scholar hiển thị ở trạng thái vô hiệu kèm giải thích; hệ thống không gọi nguồn này. | S | 1, 9 |

### 15.3 Chạy cào và điều phối (FR-J)

| ID | Yêu cầu | Ưu tiên | Mục |
| --- | --- | --- | --- |
| FR-J1 | Khi người dùng bấm cào, hệ thống tạo một lần chạy, trả mã lần chạy ngay và xử lý nền. | M | 7 |
| FR-J2 | Hệ thống cho xem trạng thái và tiến độ của lần chạy theo từng nguồn. | M | 7, 8 |
| FR-J3 | Người dùng hủy được lần chạy đang diễn ra; dữ liệu đã lưu giữ nguyên, trạng thái là đã hủy. | S | 7 |
| FR-J4 | Một nguồn lỗi không làm hỏng cả lần chạy: hệ thống ghi lỗi theo nguồn, các nguồn còn lại tiếp tục, kết thúc ở trạng thái từng phần. | M | 6.4, 7 |
| FR-J5 | Hệ thống tự thử lại khi gặp 429 hoặc 5xx với backoff và tôn trọng Retry-After. | M | 6.4 |
| FR-J6 | Chạy lại cùng truy vấn không tạo bài trùng (idempotent). | M | 7 |
| FR-J7 | Hệ thống không cho hai lần chạy cùng truy vấn diễn ra đồng thời. | S | 10 |
| FR-J8 | Đóng tab không làm dừng job; mở lại phải thấy đúng trạng thái. | S | 10 |
| FR-J9 | Khi kết quả vượt giới hạn, hệ thống cắt và báo rõ là đã cắt. | M | 10 |

### 15.4 Chuẩn hóa và loại trùng (FR-D)

| ID | Yêu cầu | Ưu tiên | Mục |
| --- | --- | --- | --- |
| FR-D1 | Hệ thống chuẩn hóa DOI (chữ thường, bỏ tiền tố URL và `doi:`, bỏ khoảng trắng). | M | 5 |
| FR-D2 | Hệ thống chuyển dữ liệu của hai nguồn về một schema chung: DOI, tiêu đề, tác giả, năm, nơi xuất bản, abstract, trích dẫn, trạng thái OA, đường dẫn OA. | M | 4, 6.2, 6.3 |
| FR-D3 | Hệ thống dựng lại abstract dạng văn bản từ inverted index của OpenAlex. | M | 6.2 |
| FR-D4 | Hệ thống loại trùng theo DOI đã chuẩn hóa. | M | 5 |
| FR-D5 | Khi thiếu DOI, hệ thống so tiêu đề đã chuẩn hóa, năm lệch tối đa 1 và độ tương đồng từ 0,95. | S | 5 |
| FR-D6 | Với ca không chắc chắn, hệ thống không gộp mà gắn cờ nghi trùng để người dùng xem. | S | 5 |
| FR-D7 | Khi gộp, hệ thống giữ abstract dài hơn, số trích dẫn lớn hơn, đường dẫn OA còn trống, và ghi thêm nguồn gốc. | M | 5 |
| FR-D8 | Người dùng bật hoặc tắt loại trùng; khi tắt vẫn bảo toàn ràng buộc DOI duy nhất. | S | 5 |
| FR-D9 | Hệ thống xử lý được bài thiếu DOI, abstract, tác giả hoặc năm mà không lỗi. | M | 10 |

### 15.5 Lưu trữ và nhật ký (FR-L)

| ID | Yêu cầu | Ưu tiên | Mục |
| --- | --- | --- | --- |
| FR-L1 | Hệ thống lưu bài báo vào SQLite với trạng thái ban đầu chỉ có metadata. | M | 4 |
| FR-L2 | Hệ thống lưu đầy đủ tham số mỗi lần chạy (query gốc, nguồn, bộ lọc) để tái lập. | M | 4, 7 |
| FR-L3 | Hệ thống lưu các số liệu: tổng tìm thấy, theo nguồn, trùng, mới, bị lọc; tính từ dữ liệu thật, phục vụ giai đoạn Identification của PRISMA. | M | 7 |
| FR-L4 | Hệ thống lưu nguồn gốc từng bài (nguồn nào, lần chạy nào). | M | 4 |
| FR-L5 | Hệ thống ghi tên nguồn và thời điểm gọi API cho mỗi lần chạy. | S | 4 |
| FR-L6 | Dữ liệu còn nguyên sau khi tải lại trang hoặc khởi động lại máy chủ. | M | 4 |

### 15.6 Danh sách và quản lý bài báo (FR-P)

| ID | Yêu cầu | Ưu tiên | Mục |
| --- | --- | --- | --- |
| FR-P1 | Bảng kết quả hiển thị: tiêu đề, tác giả, năm, trích dẫn, DOI, nguồn, trạng thái OA. | M | 9 |
| FR-P2 | Hệ thống phân trang phía máy chủ. | M | 8 |
| FR-P3 | Người dùng sắp xếp theo cột. | M | 8, 9 |
| FR-P4 | Người dùng tìm trong bảng và lọc theo năm, nguồn, OA. | S | 8, 9 |
| FR-P5 | Người dùng xem abstract và chi tiết từng bài. | M | 8, 9 |
| FR-P6 | Người dùng xóa bài và hoàn tác ngay sau khi xóa. | S | 8, 9 |
| FR-P7 | Hệ thống có lịch sử tìm kiếm: xem truy vấn, thời gian, số liệu từng lần; cho chạy lại. | S | 9 |
| FR-P8 | Sau mỗi lần chạy, hệ thống hiện tóm tắt bằng số liệu thật. | M | 7, 9 |
| FR-P9 | Sau khi xong, hệ thống có lối đi sang Module 2. | C | 9 |

### 15.7 Xuất dữ liệu (FR-X)

| ID | Yêu cầu | Ưu tiên | Mục |
| --- | --- | --- | --- |
| FR-X1 | Người dùng xuất danh sách bài báo ra CSV (UTF-8 có BOM). | S | 8 |
| FR-X2 | Khi xuất CSV, ô bắt đầu bằng `=`, `+`, `-`, `@` phải được thêm dấu nháy đơn phía trước. | M | 8 |
| FR-X3 | Người dùng xuất BibTeX hoặc RIS. | C | — |

### 15.8 Trạng thái giao diện và lỗi (FR-U)

| ID | Yêu cầu | Ưu tiên | Mục |
| --- | --- | --- | --- |
| FR-U1 | Mọi khối dữ liệu có đủ bốn trạng thái: đang tải, rỗng, lỗi (kèm nút thử lại), thành công. | M | 9 |
| FR-U2 | Mọi lỗi API trả JSON thống nhất gồm mã, thông điệp, chi tiết. | M | 8 |
| FR-U3 | Hệ thống escape mọi dữ liệu bên ngoài (tiêu đề, tác giả, abstract) khi hiển thị. | M | 9 |
| FR-U4 | Nút chỉ có biểu tượng có nhãn truy cập; modal đóng bằng Esc và trả lại focus. | S | 9 |

### 15.9 Tổng hợp và ghi chú

- **Tổng cộng 53 yêu cầu:** 35 M, 15 S, 3 C (tính theo các bảng trên).
- **Các FR phụ thuộc quyết định ở mục 13:** FR-Q7 (ngôn ngữ truy vấn), FR-F5 (giới hạn bài), FR-P6 (hoàn tác), FR-X3 (định dạng xuất).
- **Ngoài phạm vi, không có FR:** Google Scholar thật, tải PDF, bóc tách JSON, phân tích Gap, đăng nhập và nhiều người dùng.
- **Chưa gồm yêu cầu phi chức năng** (hiệu năng, bảo mật, độ tin cậy); có thể tách thành mục NFR riêng.
- Nên đánh số FR trong tên test và commit để truy vết từ yêu cầu đến mã nguồn.

## 16. User story

*Soạn từ 53 FR ở mục 15; 29 story phủ toàn bộ FR. Vai trò: **Nhà nghiên cứu** (người chạy tìm kiếm) và **Người rà soát** (đồng tác giả xem lại kết quả). Tiêu chí nghiệm thu viết theo dạng Cho / Khi / Thì. Sau mỗi tiêu đề là các FR liên quan và mức ưu tiên (M, S, C).*

### Epic 1 – Truy vấn

**US-01 – Nhập chủ đề nghiên cứu** (FR-Q1 · M)

Là một nhà nghiên cứu, tôi muốn nhập từ khóa tự do, để bắt đầu một đợt tìm kiếm tài liệu.

- Cho ô từ khóa trống, khi tôi bấm tạo truy vấn, thì hệ thống báo cần nhập từ khóa.
- Cho từ khóa dài hơn 200 ký tự, khi tôi gửi, thì hệ thống từ chối và nêu giới hạn.

**US-02 – AI gợi ý Boolean query** (FR-Q2, Q5, Q7 · M, riêng Q5 là S và Q7 là C)

Là một nhà nghiên cứu, tôi muốn AI mở rộng từ khóa thành Boolean query, để không phải tự nghĩ các từ đồng nghĩa và ghép toán tử.

- Cho một từ khóa hợp lệ, khi tôi bấm "AI mở rộng query", thì tôi nhận một query và các nhóm khái niệm kèm ghi chú.
- Cho AI trả query sai cú pháp, khi hệ thống phát hiện, thì nó tự thử lại tối đa 2 lần rồi mới báo lỗi rõ ràng.
- Cho từ khóa tiếng Việt, khi tôi bấm mở rộng, thì query trả về bằng tiếng Anh (nếu quyết định ở mục 13 chọn hỗ trợ).

**US-03 – Chỉnh sửa và kiểm tra query** (FR-Q3, Q4 · M)

Là một nhà nghiên cứu, tôi muốn sửa tay query và được kiểm tra cú pháp ngay, để chắc chắn query chạy đúng ý mình.

- Cho query trong ô Boolean, khi tôi sửa, thì nút chạy dùng đúng bản tôi vừa sửa, không dùng bản AI gốc.
- Cho query thiếu ngoặc hoặc thừa toán tử, khi tôi ngừng gõ, thì hệ thống chỉ ra lỗi cụ thể và chặn nút chạy.

**US-04 – Query chạy đúng trên từng nguồn** (FR-Q6 · M)

Là một nhà nghiên cứu, tôi muốn hệ thống tự chuyển query sang cú pháp của từng nguồn, để không phải viết lại cho OpenAlex và Semantic Scholar.

- Cho một query hợp lệ, khi tôi chạy trên cả hai nguồn, thì mỗi nguồn nhận query đúng cú pháp riêng và cùng ý nghĩa.

### Epic 2 – Nguồn và bộ lọc

**US-05 – Chọn nguồn dữ liệu** (FR-F1, F6 · M, riêng F6 là S)

Là một nhà nghiên cứu, tôi muốn chọn nguồn cần quét, để kiểm soát phạm vi tìm kiếm.

- Cho không nguồn nào được chọn, khi tôi bấm cào, thì hệ thống không chạy và nhắc chọn ít nhất một nguồn.
- Cho Google Scholar, khi tôi nhìn vào danh sách nguồn, thì nó bị vô hiệu kèm lý do và không bao giờ được gọi.

**US-06 – Đặt bộ lọc** (FR-F2, F3, F4 · M, riêng F4 là S)

Là một nhà nghiên cứu, tôi muốn lọc theo năm, số trích dẫn và Open Access, để chỉ lấy bài đúng phạm vi tổng quan.

- Cho năm bắt đầu lớn hơn năm kết thúc, khi tôi gửi, thì hệ thống từ chối và giải thích.
- Cho số trích dẫn tối thiểu âm hoặc không phải số nguyên, khi tôi nhập, thì hệ thống báo không hợp lệ.
- Cho bật "chỉ Open Access", khi chạy xong, thì mọi bài trong kết quả đều có trạng thái Open Access.

**US-07 – Giới hạn số bài mỗi lần chạy** (FR-F5, J9 · M)

Là một nhà nghiên cứu, tôi muốn đặt số bài tối đa và biết khi kết quả bị cắt, để không bị bất ngờ về độ đầy đủ.

- Cho giới hạn mặc định 200, khi truy vấn có nhiều kết quả hơn, thì hệ thống dừng ở giới hạn và hiển thị rõ "đã cắt".
- Cho tôi đổi giới hạn, khi chạy lại, thì hệ thống dùng giá trị mới.

### Epic 3 – Chạy cào và theo dõi

**US-08 – Bắt đầu cào và xem tiến độ** (FR-J1, J2, J8 · M, riêng J8 là S)

Là một nhà nghiên cứu, tôi muốn bấm cào rồi xem tiến độ theo từng nguồn, để biết hệ thống đang làm gì.

- Cho query và bộ lọc hợp lệ, khi tôi bấm cào, thì tôi nhận mã lần chạy ngay và thấy thanh tiến độ.
- Cho tôi đóng tab giữa chừng, khi mở lại, thì lần chạy vẫn tiếp tục và hiển thị đúng trạng thái.

**US-09 – Hủy lần chạy** (FR-J3 · S)

Là một nhà nghiên cứu, tôi muốn hủy khi nhận ra query sai, để khỏi chờ và khỏi tốn lượt gọi API.

- Cho một lần chạy đang diễn ra, khi tôi bấm Hủy, thì nó dừng, có trạng thái "đã hủy" và các bài đã lưu được giữ nguyên.

**US-10 – Chịu được lỗi nguồn** (FR-J4, J5 · M)

Là một nhà nghiên cứu, tôi muốn một nguồn lỗi không làm mất kết quả của nguồn còn lại, để không phải chạy lại toàn bộ.

- Cho Semantic Scholar trả 429, khi hệ thống gặp, thì nó chờ theo Retry-After và thử lại có giãn cách.
- Cho một nguồn vẫn lỗi sau các lần thử, khi lần chạy kết thúc, thì trạng thái là "từng phần", lỗi được ghi theo nguồn và nguồn kia vẫn có kết quả.

**US-11 – Chạy lại an toàn** (FR-J6, J7 · M, riêng J7 là S)

Là một nhà nghiên cứu, tôi muốn chạy lại cùng truy vấn mà không sinh bài trùng, để cập nhật kết quả mà không dọn dữ liệu.

- Cho một truy vấn đã chạy, khi tôi chạy lại ngay, thì số bài mới bằng 0.
- Cho một lần chạy cùng truy vấn đang diễn ra, khi tôi bấm chạy thêm lần nữa, thì hệ thống từ chối và chỉ tới lần đang chạy.

### Epic 4 – Chuẩn hóa và loại trùng

**US-12 – Dữ liệu thống nhất giữa các nguồn** (FR-D2, D3, D9 · M)

Là một nhà nghiên cứu, tôi muốn bài từ hai nguồn có cùng cấu trúc, để so sánh và đọc không bị lệch.

- Cho bài từ OpenAlex và từ Semantic Scholar, khi lưu, thì cả hai có cùng các trường chuẩn.
- Cho abstract OpenAlex ở dạng inverted index, khi lưu, thì tôi đọc được đoạn văn bản hoàn chỉnh.
- Cho bài thiếu DOI, abstract, tác giả hoặc năm, khi lưu, thì hệ thống không lỗi và hiển thị trường trống rõ ràng.

**US-13 – Loại trùng theo DOI** (FR-D1, D4, D7 · M)

Là một nhà nghiên cứu, tôi muốn cùng một bài từ hai nguồn chỉ xuất hiện một lần, để số liệu tổng quan không bị thổi phồng.

- Cho hai bản có DOI chỉ khác chữ hoa hoặc tiền tố URL, khi lưu, thì chúng được coi là một bài.
- Cho một bài trùng, khi gộp, thì bản giữ lại có abstract dài hơn, trích dẫn lớn hơn và ghi cả hai nguồn.

**US-14 – Phát hiện trùng khi thiếu DOI** (FR-D5, D6 · S)

Là một người rà soát, tôi muốn hệ thống bắt các bản trùng không có DOI nhưng không tự gộp bừa, để không mất bài đúng.

- Cho hai bài tiêu đề gần như giống nhau, năm lệch tối đa 1, khi độ tương đồng từ 0,95, thì chúng được coi là trùng.
- Cho một ca không chắc chắn, khi hệ thống không gộp, thì bài được gắn cờ nghi trùng để tôi quyết định.

**US-15 – Tắt loại trùng khi cần** (FR-D8 · S)

Là một nhà nghiên cứu, tôi muốn tắt loại trùng khi muốn xem dữ liệu thô, để kiểm tra từng nguồn.

- Cho loại trùng đang tắt, khi lưu, thì hai bản vẫn được giữ riêng nhưng không bao giờ có hai bài cùng DOI.

### Epic 5 – Lưu trữ và nhật ký tìm kiếm

**US-16 – Lưu để tái lập** (FR-L1, L2, L4, L5 · M, riêng L5 là S)

Là một nhà nghiên cứu, tôi muốn mỗi lần tìm được ghi lại đầy đủ, để chứng minh và lặp lại quy trình trong bài tổng quan.

- Cho một lần chạy xong, khi tôi xem nhật ký, thì thấy query gốc, nguồn, bộ lọc, thời điểm và nguồn gọi API.
- Cho một bài trong danh sách, khi tôi xem chi tiết, thì thấy nó đến từ nguồn nào và lần chạy nào.

**US-17 – Số liệu cho sơ đồ PRISMA** (FR-L3, P8 · M)

Là một người rà soát, tôi muốn thấy số bài tìm thấy, theo nguồn, trùng, mới và bị lọc, để điền giai đoạn Identification của PRISMA.

- Cho một lần chạy xong, khi hệ thống hiện tóm tắt, thì mọi con số được tính từ dữ liệu thật và cộng khớp nhau.

**US-18 – Dữ liệu không mất** (FR-L6 · M)

Là một nhà nghiên cứu, tôi muốn dữ liệu còn nguyên sau khi tải lại trang hoặc khởi động lại máy chủ, để không phải cào lại.

- Cho dữ liệu đã lưu, khi tôi tải lại trang hoặc khởi động lại máy chủ, thì danh sách và nhật ký vẫn đầy đủ.

### Epic 6 – Danh sách và quản lý bài

**US-19 – Xem và sắp xếp kết quả** (FR-P1, P2, P3 · M)

Là một nhà nghiên cứu, tôi muốn xem bảng bài báo có phân trang và sắp xếp, để duyệt nhanh một tập kết quả lớn.

- Cho nhiều hơn một trang kết quả, khi tôi chuyển trang, thì dữ liệu tải từ máy chủ mà không đứng giao diện.
- Cho tôi bấm tiêu đề một cột, khi sắp xếp, thì toàn bộ tập kết quả (không chỉ trang hiện tại) được xếp theo cột đó.

**US-20 – Tìm và lọc trong kết quả** (FR-P4 · S)

Là một nhà nghiên cứu, tôi muốn tìm theo từ và lọc theo năm, nguồn, Open Access, để thu hẹp danh sách khi rà soát.

- Cho từ tôi gõ vào ô tìm, khi hệ thống lọc, thì ô nhập không mất focus và bảng cập nhật đúng.

**US-21 – Đọc abstract** (FR-P5 · M)

Là một người rà soát, tôi muốn mở abstract và chi tiết từng bài, để quyết định bài có liên quan hay không.

- Cho một bài trong bảng, khi tôi bấm vào tiêu đề, thì hiện abstract, tác giả, năm, trích dẫn, DOI và nguồn.
- Cho bài không có abstract, khi mở, thì hệ thống ghi rõ "không có abstract".

**US-22 – Xóa và hoàn tác** (FR-P6 · S)

Là một nhà nghiên cứu, tôi muốn xóa bài không liên quan và hoàn tác nếu lỡ tay, để không mất dữ liệu ngoài ý muốn.

- Cho một bài vừa xóa, khi tôi bấm Hoàn tác trong thời gian cho phép, thì bài trở lại như cũ.

**US-23 – Lịch sử tìm kiếm** (FR-P7 · S)

Là một nhà nghiên cứu, tôi muốn xem các lần chạy trước và chạy lại, để theo dõi và lặp lại tìm kiếm theo thời gian.

- Cho danh sách lịch sử, khi tôi chọn một lần chạy, thì thấy truy vấn, thời gian, số liệu và có nút chạy lại.

**US-24 – Chuyển sang bước tải PDF** (FR-P9 · C)

Là một nhà nghiên cứu, tôi muốn có lối đi thẳng sang Module 2 sau khi cào xong, để tiếp tục quy trình liền mạch.

- Cho lần chạy vừa xong, khi tôi bấm "Sang bước 2", thì tôi tới Module 2 với tập bài vừa lưu.

### Epic 7 – Xuất dữ liệu

**US-25 – Xuất CSV an toàn** (FR-X1, X2 · X1 là S, X2 là M)

Là một nhà nghiên cứu, tôi muốn xuất danh sách ra CSV mở được trong Excel, để chia sẻ và lưu trữ.

- Cho danh sách bài, khi tôi xuất, thì file CSV UTF-8 có BOM hiển thị đúng tiếng Việt trong Excel.
- Cho một ô bắt đầu bằng =, +, - hoặc @, khi xuất, thì ô được thêm dấu nháy đơn phía trước để không bị chạy như công thức.

**US-26 – Xuất BibTeX hoặc RIS** (FR-X3 · C)

Là một nhà nghiên cứu, tôi muốn xuất BibTeX hoặc RIS, để nạp thẳng vào Zotero hoặc EndNote.

- Cho danh sách bài, khi tôi chọn BibTeX hoặc RIS, thì file nhập được vào trình quản lý tài liệu tham khảo mà không lỗi.

### Epic 8 – Trạng thái giao diện, lỗi và truy cập

**US-27 – Luôn biết hệ thống đang ở trạng thái nào** (FR-U1, U2 · M)

Là một nhà nghiên cứu, tôi muốn mỗi khối hiển thị rõ đang tải, rỗng, lỗi hoặc thành công, để không phải đoán khi có sự cố.

- Cho một lời gọi lỗi, khi hệ thống phản hồi, thì tôi thấy thông điệp dễ hiểu kèm nút thử lại, còn máy chủ trả JSON thống nhất gồm mã, thông điệp và chi tiết.
- Cho danh sách chưa có bài, khi mở, thì hiện trạng thái rỗng kèm hướng dẫn bước đầu tiên.

**US-28 – Hiển thị an toàn** (FR-U3 · M)

Là một người dùng, tôi muốn nội dung từ nguồn ngoài không thể chạy mã trong trang, để dữ liệu bài báo không gây rủi ro bảo mật.

- Cho tiêu đề, tác giả hoặc abstract chứa thẻ HTML hoặc script, khi hiển thị, thì chúng hiện như văn bản thuần và không được thực thi.

**US-29 – Dùng được bằng bàn phím và trình đọc màn hình** (FR-U4 · S)

Là một người dùng dùng bàn phím hoặc trình đọc màn hình, tôi muốn thao tác được toàn bộ giao diện, để công cụ không loại trừ ai.

- Cho nút chỉ có biểu tượng, khi trình đọc màn hình đọc, thì nút có nhãn mô tả.
- Cho một hộp thoại đang mở, khi tôi nhấn Esc, thì nó đóng và focus quay về nút đã mở nó.

### 16.1 Định nghĩa hoàn thành (Definition of Done)

- Mọi tiêu chí nghiệm thu của story đều có test tự động, tên test chứa mã story hoặc mã FR.
- Test chạy bằng mock, không gọi API thật; nếu story cần kiểm chứng nguồn thật thì chạy thêm kịch bản `smoke_live`.
- Không có khóa API hay email trong mã nguồn; lỗi hiển thị bằng thông điệp dễ hiểu.
- Câu hỏi còn mở ở mục 13 đã có quyết định hoặc có giả định ghi trong `docs/decisions.md`.
