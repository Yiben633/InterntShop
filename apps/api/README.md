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

`GET /api/v1/health/live` kiểm tra tiến trình và không gọi DB. `GET /api/v1/health/ready` chạy `SELECT 1` bằng role ứng dụng; trả 503 nếu thiếu cấu hình hoặc DB không kết nối được. Lỗi không kèm chi tiết kết nối.

## Hợp đồng lỗi và request ID

BE-004 trả lỗi theo dạng `{"error":{"code":"…","message":"…","retryable":false,"request_id":"…"}}`; lỗi kiểm tra dữ liệu có thể thêm `fields` gồm `path` và `code`. Mọi phản hồi đều có header `X-Request-ID` do máy chủ tạo, trùng với `error.request_id` trên phản hồi lỗi. Mã và thông báo được chọn từ danh sách an toàn; giá trị gửi lên, nội dung exception và stack trace không được đưa vào body. Lỗi 429 và 503 có `retryable: true`; các lỗi yêu cầu khác và lỗi nội bộ có `retryable: false`.

## Nhật ký request

BE-005 ghi mỗi request thành một dòng JSON vào stderr, với thời điểm, mức log, event, `request_id`, method, route mẫu, mã HTTP và thời lượng. Formatter chỉ xuất các trường trong allowlist; không ghi body, query string, cookie, authorization header, nội dung exception hay stack trace. Route được ghi theo mẫu đã đăng ký; đường dẫn không khớp chỉ ghi `unmatched`. Access log mặc định của Uvicorn bị tắt để không ghi lại query string bên cạnh log JSON an toàn.

## Kết nối DB theo request

BE-002 đọc `infra/.env` từ gốc kho rồi áp biến môi trường tiến trình ghi đè. `INTENTSHOP_DB_TARGET` chọn `dev` hoặc `test` và mặc định là `dev`. URL phải khớp target, cổng host và role ứng dụng. URL migration hoặc admin bị từ chối. Engine chỉ được tạo khi một route thật sự yêu cầu phiên DB nên liveness vẫn chạy khi DB chưa cấu hình.

Inject `get_db` bằng `Depends(get_db)`. Dependency tạo một SQLAlchemy `Session` cho từng request, rollback khi exception truyền ra ngoài và luôn đóng phiên. Route ghi dữ liệu bọc phần thay đổi bằng `with session.begin():`; thành công thì commit, lỗi thì rollback. Chỉ DB được chọn nhận kết nối.

Kiểm thử ngoại tuyến dùng SQLite tạm trong bộ nhớ để thử commit, rollback và request kế tiếp. Bộ `infra/tests/check_postgres.py` còn diễn tập cùng luồng session trên PostgreSQL của project Compose tạm, với role ứng dụng và database test riêng. Nó kiểm tra readiness 200 khi DB sẵn sàng và 503 khi cổng DB không có server, trong khi liveness luôn 200.
