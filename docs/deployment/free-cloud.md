# Triển khai LitLens cá nhân: Vercel + Render + Neon + Drive

Trạng thái: code hỗ trợ cloud đã được chuẩn bị. Tài khoản, OAuth, database thật và
domain phải được kết nối trước khi có URL sử dụng được. Không có bí mật hay PDF cá
nhân nào nằm trong repository.

## Kiến trúc đã chọn

```text
Browser -- HTTPS + Basic Auth --> Vercel / Next.js
                                  |
                         /backend/* proxy (server only)
                         x-litlens-api-key
                                  |
                              Render / FastAPI
                              /           \
                         Neon Postgres   Google Drive riêng tư
                         metadata/JSON   PDF + CSV/TXT gốc
```

- Bản này là workspace cá nhân có một tài khoản truy cập chung. Chưa phải hệ thống
  nhiều người dùng với quyền riêng theo project.
- `API_ACCESS_KEY` chỉ nằm trên Render và Vercel; không có tiền tố `NEXT_PUBLIC_`.
- OAuth Drive chỉ nằm ở backend; browser không nhận token Drive. File không được
  đặt public. Server tải file tạm khi đọc/bóc tách và dọn sau khi trả kết quả.
- Database lưu `drive://FILE_ID`, hash và phiên bản, không lưu đường dẫn tạm Render.
- Các file local hiện có vẫn được hỗ trợ. Upload mới chỉ dùng Drive khi bật
  `STORAGE_BACKEND=google_drive`.

## 1. Tạo tài khoản và kết nối Google Drive

1. Tạo tài khoản Neon, Render và Vercel bằng GitHub của bạn.
2. Trong Google Cloud Console, tạo project, bật **Google Drive API**.
3. Cấu hình Google Auth Platform / OAuth consent screen, khai báo email của bạn.
4. Tạo OAuth client loại **Desktop app**, tải client JSON về máy. Không commit file.
5. Chạy trong `slr`:

   ```powershell
   uv sync --frozen
   uv run python scripts/connect_drive.py --client-json "C:\duong-dan\client_secret.json"
   ```

6. Đăng nhập Google trong cửa sổ được mở và cấp quyền `drive.file`. Script tạo một
   folder LitLens riêng tư, ghi thông tin vào `.env.drive`; không in token ra console.
   Chỉ folder/file do ứng dụng tạo được truy cập theo scope này.
7. Chép các biến `GOOGLE_DRIVE_*` từ `.env.drive` vào Render Environment khi tới bước 4.

OAuth app ở chế độ External/Testing thường cấp refresh token hết hạn sau 7 ngày
với scope Drive. Chuyển publishing status sang Production phù hợp với tài khoản
cá nhân trước khi dùng lâu dài; làm các bước xác minh Google yêu cầu nếu có. Không
dùng tài khoản service account độc lập để ghi vào My Drive vì không có quota sở hữu.

## 2. Tạo database Neon

1. Tạo project Neon, chọn vùng gần backend Render; tạo database LitLens.
2. Lấy connection string PostgreSQL, giữ `sslmode=require` và các tham số TLS Neon cung cấp.
3. Nếu chuyển dữ liệu cũ, tạo `slr/.env.cloud` bằng cách chép nội dung `.env.drive`
   rồi thêm:

   ```dotenv
   DATABASE_URL="postgresql://USER:PASSWORD@NEON_HOST/DB?sslmode=require"
   DATA_DIR="./data"
   MAX_PDF_SIZE_MB=3
   ```

   File `.env.cloud` được gitignore. Không gửi nội dung lên chat hoặc GitHub.

## 3. Chuyển dữ liệu cũ (trước khi tạo service Render)

Database đích phải trống và đã có schema. Dừng LitLens local trong lúc sao lưu và
chuyển dữ liệu; sao lưu toàn bộ `slr/data` ra thư mục riêng ngoài repository.
Không xóa dữ liệu gốc. Cập nhật migration thư viện local trước nếu đang dùng bản cũ.

```powershell
# Cwd: slr. Alembic đọc database cloud từ file riêng, không sửa .env local.
$env:LITLENS_ENV_FILE = ".env.cloud"
uv run alembic upgrade head
Remove-Item Env:\LITLENS_ENV_FILE

# Xem số dòng; không upload file hoặc ghi dữ liệu.
uv run python scripts/migrate_cloud.py --source data/litlens.db --source-data-dir data --env-file .env.cloud

# Chỉ chạy sau khi đã sao lưu và kiểm tra dry-run.
uv run python scripts/migrate_cloud.py --source data/litlens.db --source-data-dir data --env-file .env.cloud --apply
```

Script kiểm tra file nguồn nằm trong data dir, upload PDF và CSV/TXT gốc lên Drive,
giữ ID và lịch sử của các bảng, sửa sequence PostgreSQL và kiểm tra số dòng trong
một transaction. Không sửa SQLite nguồn. Nếu DB lỗi, transaction rollback; các file
đã upload có thể còn trên Drive, được nhận lại theo hash khi chạy lại.

Nếu dữ liệu nguồn có file thiếu hoặc lớn hơn giới hạn, khắc phục trước khi apply.
Nếu muốn bắt đầu với workspace trống, chỉ tạo Neon rồi bỏ qua việc chuyển dữ liệu;
Render sẽ tạo project mặc định lúc khởi động.

## 4. Deploy backend Render

1. Render → New Blueprint → chọn repo `egbertbritannia-cpu/lit-lens` và nhánh triển khai.
2. Render đọc `render.yaml` ở gốc repo: Docker service Free, region Singapore,
   thư mục nguồn `slr`. Chỉ chạy **1 worker / 1 instance**.
3. Điền `DATABASE_URL` và bốn biến `GOOGLE_DRIVE_*`. Nếu dùng AI, thêm
   `GEMINI_API_KEY` trong Environment của service và chọn `GEMINI_MODEL` có quyền
   sử dụng trong tài khoản AI Studio. Blueprint không yêu cầu khóa AI khi triển khai;
   các chức năng quản lý paper và PDF vẫn dùng được khi chưa cấu hình AI.
4. `API_ACCESS_KEY` được Render sinh tự động. Giữ lại giá trị này để đưa vào Vercel.
5. Deploy; kiểm tra `https://TEN-API.onrender.com/health` có `status: ok`.
   Các endpoint khác phải trả 401 nếu gọi không có `x-litlens-api-key`.

Có thể triển khai phần metadata trước khi cấp quyền Drive: giữ
`STORAGE_BACKEND=google_drive` và bổ sung OAuth sau. API vẫn phục vụ project/paper;
`/health` trả `services.storage_configured: false`. Upload file trả 503
`DRIVE_NOT_CONFIGURED` và không ghi file xuống ổ tạm. Chỉ nghiệm thu lưu trữ PDF
khi đã kết nối Drive và kiểm tra upload, đọc lại sau restart.

Khi triển khai bằng CLI, có thể dùng secret file `litlens.env` trên Render và đặt
`LITLENS_ENV_FILE=/etc/secrets/litlens.env`; cả API và Alembic đọc cùng file này.
Không commit secret file hoặc đưa bí mật vào tham số dòng lệnh.

Mặc định cloud giới hạn file 3 MB để phù hợp giới hạn request/response qua Vercel
Functions. File lớn cần luồng upload/download trực tiếp có phân quyền hoặc backend
public có session riêng; không chỉ tăng `MAX_PDF_SIZE_MB` rồi giả định proxy sẽ nhận.

## 5. Deploy frontend Vercel

1. Vercel → Add New Project → import cùng repo/nhánh.
2. Chọn **Root Directory = `slr-web`**, framework Next.js.
3. Khai báo các biến production (không đưa vào source):

   | Biến | Giá trị |
   |---|---|
   | `NEXT_PUBLIC_API_BASE_URL` | `/backend` |
   | `API_INTERNAL_URL` | `https://TEN-API.onrender.com` |
   | `API_ACCESS_KEY` | Cùng giá trị trên Render |
   | `APP_ACCESS_USERNAME` | `litlens` hoặc tên bạn chọn, ký tự ASCII |
   | `APP_ACCESS_PASSWORD` | Mật khẩu dài, ngẫu nhiên, ký tự ASCII |

4. Deploy. Mở URL `*.vercel.app`, trình duyệt yêu cầu đăng nhập Basic Auth qua HTTPS.
5. Cấu hình cùng biến cho Preview nếu muốn dùng preview deployment. Deploy trên
   Vercel thiếu mật khẩu hoặc thiếu khóa proxy sẽ từ chối truy cập, không mở dữ liệu.

Mọi thao tác đi cùng origin qua `/backend`; Render không cần CORS public. Không nhập
`API_INTERNAL_URL` vào biến `NEXT_PUBLIC_API_BASE_URL` khi dùng kiến trúc proxy này.

## 6. Nghiệm thu trên tài khoản thật

- Mở site bằng cửa sổ chưa đăng nhập: bị yêu cầu xác thực.
- Tạo project, nhập CSV, xem từng dòng; sửa DOI lỗi và retry.
- Upload PDF <= 3 MB, mở reader và dữ liệu bóc tách; xác nhận file Drive vẫn private.
- Restart Render, mở lại PDF và retry CSV cũ: vẫn hoạt động.
- Tạo/sửa schema, chọn project, tải lại trang: dữ liệu giữ trong Neon.
- Thử PDF lớn, OAuth mất quyền và AI thiếu quota: có lỗi rõ ràng, không ghi nhận thành công giả.
- Kiểm tra Drive, Neon, Vercel và Render usage; dùng domain mặc định để không có phí tên miền.

## Giới hạn và phục hồi

- Render Free ngủ sau 15 phút không có traffic, có thể mất khoảng 1 phút để mở lại.
  Proxy trả thông báo thử lại nếu lần gọi đầu quá lâu; frontend phải thử lại sau đó.
- Tác vụ đang chạy khi server bị dừng được đánh dấu failed lúc khởi động. Các dòng
  import đã thành công được giữ và retry bỏ qua chúng. PDF/bóc tách chạy lại theo đợt;
  chưa có worker/queue bền vững chạy liên tục hoặc bảo đảm tự tiếp tục.
- Drive không phải CDN: mất quyền/xóa file trực tiếp trên Drive sẽ làm reader lỗi.
  Danh sách có PDF dựa trên tham chiếu đã lưu; quyền thật được kiểm tra lúc mở.
- SQL/JSON có thể lớn; quota database không dùng để chứa nội dung PDF.
- Giữ backup database và file riêng. Free tier không thay thế chiến lược backup.
- Gemini Free Tier phụ thuộc model/tài khoản/quota; `GEMINI_MODEL` cấu hình được.
- Không cam kết dịch vụ luôn hoạt động hoặc tổng chi phí luôn bằng 0 ngoài hạn mức.

## Nguồn chính thức

- https://render.com/docs/free
- https://render.com/docs/blueprint-spec
- https://vercel.com/docs/functions/limitations
- https://vercel.com/docs/plans/hobby
- https://neon.com/docs/guides/sqlalchemy
- https://developers.google.com/workspace/drive/api/guides/manage-uploads
- https://developers.google.com/workspace/drive/api/guides/manage-downloads
- https://developers.google.com/identity/protocols/oauth2#expiration
- https://ai.google.dev/gemini-api/docs/pricing
