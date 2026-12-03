# LitLens — Full 5-Module Systematic Literature Review Workbench

LitLens là nền tảng tổng quan tài liệu có hệ thống (SLR) gồm 5 module tích hợp đầu-cuối (Modules 0–4), thiết kế theo phong cách Editorial trên nền **Next.js 15 + React 19 + Tailwind CSS + TypeScript strict (`slr-web`)** và **Python 3.11+ FastAPI + SQLAlchemy 2.x + Alembic + SQLite WAL (`slr-api`)**, đồng bộ qua hợp đồng **OpenAPI 3.1 (`contracts/openapi.json`)**.

## Kiến trúc & 5 Module

- **Module 0 (`Quản lý Dự án & Dynamic JSON Schema`):** Tạo, đổi tên, nhân bản (cô lập file PDF), xóa dự án (giữ tối thiểu 1 dự án), cấu hình RQ/PICO, tiêu chí Inclusion/Exclusion, tùy biến Dynamic Extraction Schema và tra cứu bảng `papers` trực tiếp trong SQLite.
- **Module 1 (`Tìm kiếm & Sàng lọc`):** Mở rộng từ khóa tiếng Anh sang Boolean query bằng Gemini (`QueryExpander` + retry cú pháp), kiểm tra cú pháp AST (`boolean_ast.py`), chuyển dịch sang OpenAlex & Semantic Scholar (`/paper/search/bulk`), cào nền lưu SQLite kèm loại trùng theo project (`UNIQUE(project_id, doi)` + `rapidfuzz` ≥ 0.95 auto-merge, `0.85..0.94` gắn cờ `"Nghi trùng"`), sàng lọc `Include / Exclude` + hoàn tác xóa mềm + xuất CSV an toàn.
- **Module 2 (`Tải PDF`):** Chỉ xử lý tập bài `Include`, tính 3 KPI từ SQLite, tự động tải Open Access (OpenAlex `oa_url` + Unpaywall REST API) với kiểm tra SSRF (chặn private/loopback/link-local kể cả redirect) & magic bytes `%PDF-`, hỗ trợ kéo-thả/chọn tệp `.pdf` thủ công lưu tại `/data/projects/{project_id}/pdfs/{paper_id}.pdf`.
- **Module 3 (`Bóc tách JSON`):** Parse PDF sang Markdown bằng `PyMuPDF` (`pymupdf4llm`), phát hiện PDF ảnh scan để gắn trạng thái `"Cần OCR"` mà không gọi LLM, dựng Pydantic model động từ `project.extraction_schema` để bóc tách bằng Gemini 2.5 Flash và cho phép chỉnh sửa JSON lưu bền vững vào SQLite.
- **Module 4 (`Tổng hợp & PRISMA 2020`):** Thống kê PRISMA 2020 live từ SQLite, Ma trận tổng hợp với cột động theo schema dự án, tìm kiếm tức thì và xuất CSV UTF-8 BOM chống formula injection. Tính năng Phân tích Map-Reduce được đánh dấu `Phase 2 — Chưa kích hoạt`.

## Cấu hình môi trường (`.env`)

Sao chép `.env.example` thành `.env` và điền thông tin thật (không commit `.env`):

```bash
cp .env.example .env
```

Biến môi trường chính:
- `DATABASE_URL`: mặc định `sqlite:///./data/litlens.db` (Docker dùng `sqlite:////data/litlens.db`).
- `DATA_DIR`: thư mục gốc lưu DB và PDF (`/data` trong Docker).
- `GEMINI_API_KEY`: bắt buộc cho mở rộng Boolean query (Module 1) và bóc tách JSON (Module 3).
- `OPENALEX_EMAIL` / `UNPAYWALL_EMAIL`: email hợp lệ cho OpenAlex Polite Pool và Unpaywall API.
- `SEMANTIC_SCHOLAR_API_KEY`: tùy chọn; nếu thiếu hoặc bị giới hạn 429/403, lượt chạy tự ghi `source_errors` và hoàn tất ở trạng thái `partial`.

## Chạy bằng Docker Compose

Để triển khai bản cá nhân miễn phí trên Vercel + Render + Neon + Google Drive,
xem [hướng dẫn cloud](docs/deployment/free-cloud.md). Cấu hình gồm PostgreSQL,
lưu PDF/CSV bền vững trên Drive và cổng xác thực bảo vệ workspace.

```bash
docker compose up -d --build
```

- Frontend (`slr-web`): `http://localhost:3000`
- Backend (`slr-api`): `http://localhost:8000` (Swagger `/docs`, Health `/health`)

## Phát triển & Kiểm thử cục bộ

### Chuyển paper của dự án cũ vào thư viện

Sau khi nâng cấp schema, chạy xem trước rồi thực hiện chuyển dữ liệu. Lệnh giữ lại
ID paper cũ và sao chép PDF sang thư viện, đồng thời báo PDF không tìm thấy và
các trường hợp cần đối soát. Có thể chạy lại sau khi khắc phục lỗi.

```bash
cd slr
uv run python -m alembic upgrade head
uv run python scripts/migrate_to_library.py --dry-run
uv run python scripts/migrate_to_library.py
```

Với Docker Compose, chạy các lệnh sau khi dịch vụ đã khởi động:

```bash
docker compose exec slr-api uv run python scripts/migrate_to_library.py --dry-run
docker compose exec slr-api uv run python scripts/migrate_to_library.py
```

Kiểm tra thông báo về tệp thiếu và xung đột trước khi sử dụng thư viện. Paper
mới được thêm từ kết quả tìm kiếm hoặc nhập liệu sẽ được liên kết khi xử lý.

### Backend (`slr/`)

```bash
cd slr
uv sync
uv run python -m alembic upgrade head
uv run python -m mypy app
uv run python -m pytest -v
```

Kiểm tra API thật thủ công (không chạy trong CI):

```bash
cd slr
uv run python scripts/smoke_live.py --source openalex --max-results 25
```

### Frontend (`slr-web/`)

```bash
cd slr-web
npm install
npm run generate:api
npx tsc --noEmit
npm test
```

### Đồng bộ hợp đồng OpenAPI

```bash
cd slr && uv run python scripts/export_openapi.py
cd ../slr-web && npm run generate:api
```
