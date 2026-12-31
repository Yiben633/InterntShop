# IntentShop API

BE-001 tạo khung FastAPI tại `app.main:app`. Các tuyến ứng dụng dùng tiền tố `/api/v1`. OpenAPI UI ở `/docs` và tài liệu JSON ở `/openapi.json`.

Từ thư mục gốc kho, dùng môi trường đã cài `IntentShop-Gemini/requirements.txt`:

```powershell
IntentShop-Gemini/.venv/Scripts/python.exe -m uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000
```

Kiểm tra tự động ngoại tuyến:

```powershell
IntentShop-Gemini/.venv/Scripts/python.exe -B -m unittest discover -s apps/api/tests -v
```

Kiểm tra thêm qua tiến trình Uvicorn và HTTP loopback:

```powershell
IntentShop-Gemini/.venv/Scripts/python.exe -B apps/api/tests/check_server.py
```

## Kiểm tra dịch vụ

| Yêu cầu | Khi DB dùng được | Khi thiếu cấu hình, sai mật khẩu hoặc mất kết nối |
|---|---|---|
| `GET /api/v1/health/live` | 200 · `{"status":"ok"}` | 200 · Không đọc cấu hình DB |
| `GET /api/v1/health/ready` | 200 sau `SELECT 1` bằng tài khoản ứng dụng | 503 · `DATABASE_UNAVAILABLE` |

Readiness kiểm tra kết nối và truy vấn, chưa kiểm phiên bản schema. Thời hạn mở kết nối DB là 5 giây. OpenAPI ghi các mã trả về và header `X-Request-ID` cho từng tuyến.

## Hợp đồng lỗi và request ID

Máy chủ sinh một mã gồm 32 ký tự hex cho mỗi yêu cầu. Đối chiếu `X-Request-ID`, `error.request_id` và `request_id` trong log để tra cứu cùng một lượt. Ví dụ khi DB chưa sẵn sàng

```json
{"error":{"code":"DATABASE_UNAVAILABLE","message":"Database is not ready.","retryable":true,"request_id":"f67fd376fc22441c886bfb36244121fa"}}
```

Phiên bản API sai trả 404 `UNSUPPORTED_API_VERSION`. Đường dẫn lạ trong v1 trả 404 `NOT_FOUND`. Lỗi 500 trả `INTERNAL_ERROR` và thông báo chung. Chỉ 429 và 503 có `retryable: true`. API giữ các header HTTP liên quan như `Allow`, `WWW-Authenticate` hoặc `Retry-After` khi có.

Lỗi kiểm tra dữ liệu 422 có thể thêm tối đa 20 mục `fields`. Mỗi mục gồm `code` và `path`. Đường dẫn giữ tên trường đã khai báo và chỉ số danh sách, ví dụ `/items/0/quantity`. Khóa tùy ý chỉ hiện đường dẫn cấp cha hoặc `/`.

BE-006 thêm schema `RegistrationRequest` tại `app/api/v1/auth.py`. Server dùng `EmailStr` để kiểm cú pháp email, `SecretStr` để che mật khẩu khi biểu diễn schema và từ chối mật khẩu rỗng hoặc chỉ có khoảng trắng. Trường ngoài hợp đồng như `role` bị từ chối. BE-007 nối schema vào `POST /api/v1/auth/register`; route chỉ tạo vai trò `buyer`, lưu hash Argon2id trong `users.password_hash` và trả về `id`, `email`, `role`, `created_at`. Mật khẩu gốc và hash không nằm trong phản hồi hoặc access log. Email trùng theo khóa chuẩn hóa nhận 409. Migration `db010_user_password_hash` để cột nullable nhằm giữ nguyên danh tính seed từ các thẻ DB.

BE-008 thêm `POST /api/v1/auth/login`. Email không có tài khoản, mật khẩu sai và tài khoản seed cũ chưa có hash cùng nhận 401 `UNAUTHENTICATED` với thông báo giống nhau. Đăng nhập đúng tạo một hàng `sessions` mới, đặt cookie `intentshop_session` 12 giờ và trả `{ "authenticated": true }`; cookie là HttpOnly, SameSite=Lax và Secure khi request dùng HTTPS. Phản hồi không cache. Cấu hình cookie theo môi trường sẽ được hoàn tất ở BE-011.

BE-009 thêm `GET /api/v1/me`. Route chỉ chấp nhận cookie session có UUID hợp lệ, chưa bị thu hồi và có `expires_at` lớn hơn thời điểm truy vấn DB. Phản hồi thành công chỉ có `id`, `email`, `role` và đặt `Cache-Control: no-store`; thiếu, sai định dạng, không tồn tại, hết hạn hoặc đã thu hồi đều nhận 401 `UNAUTHENTICATED`.

BE-010 thêm `POST /api/v1/auth/logout`. Route thu hồi session khớp cookie nếu session còn chưa bị thu hồi, xóa cookie `intentshop_session` và trả `{ "authenticated": false }` cùng `Cache-Control: no-store`. Request lặp lại, không có cookie hoặc cookie không hợp lệ vẫn nhận cùng phản hồi; gửi lại cookie cũ không làm session hoạt động lại.

## Nhật ký

Mỗi yêu cầu tạo một dòng JSON trên stderr gồm thời điểm UTC, mức log, sự kiện, mã yêu cầu, phương thức, mẫu đường dẫn, trạng thái và thời lượng tính bằng mili giây. Lỗi 5xx có mức `error`. Mẫu đường dẫn gồm tiền tố phiên bản, ví dụ `/api/v1/health/ready`. Đường dẫn chưa khớp dùng `unmatched`, phương thức lạ dùng `OTHER`.

Log không lấy nội dung yêu cầu, query, cookie, thông tin đăng nhập hay giá trị tham số đường dẫn. API lọc dòng access log ghi URL thô của Uvicorn trong lúc gửi header. Bộ thử `check_server.py` kiểm toàn bộ stdout và stderr khi khởi động bằng lệnh trên và khi tạo ứng dụng trước khi chạy Uvicorn.

## Kết nối DB theo từng yêu cầu

`INTENTSHOP_DB_TARGET` chọn `dev` hoặc `test`, mặc định là `dev`. Đặt hai tên DB riêng biệt trong [cấu hình cục bộ](../../infra/README.md). URL phải có host, cổng hợp lệ, DB đúng đích và tài khoản ứng dụng riêng. Không ghi đè thông tin kết nối qua query. Biến môi trường tiến trình được ưu tiên cả khi thay `${POSTGRES_PORT}` trong `infra/.env`. Đặt `PYTHON_DOTENV_DISABLED=1` để chỉ đọc môi trường tiến trình.

Dùng `Depends(get_db)` để lấy một SQLAlchemy `Session` cho mỗi yêu cầu. Bọc thao tác ghi bằng `with session.begin():` để commit khi thành công và rollback khi lỗi. Dependency luôn đóng phiên. API dùng lại tối đa hai nhóm kết nối theo URL và dọn kết nối nhàn rỗi khi loại URL cũ hoặc dừng ứng dụng.

Xem [biên bản kiểm tra BE-001 đến BE-005](../../docs/qa/S02/REVIEW-BE-001-005.md) để chạy lại các ca giao dịch song song, lỗi và phục hồi trên PostgreSQL tạm.
