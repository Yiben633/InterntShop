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

`GET /api/v1/health/live` kiểm tra tiến trình. `GET /api/v1/health/ready` hiện xác nhận API stateless sẵn sàng; kết nối DB sẽ được thêm ở BE-003.

## Kết nối DB theo request

BE-002 đọc `infra/.env` từ gốc kho rồi áp biến môi trường tiến trình ghi đè. `INTENTSHOP_DB_TARGET` chọn `dev` hoặc `test` và mặc định là `dev`. URL phải khớp target, cổng host và role ứng dụng. URL migration hoặc admin bị từ chối. Engine chỉ được tạo khi một route thật sự yêu cầu phiên DB nên liveness và readiness của BE-001 vẫn chạy khi DB chưa cấu hình.

Inject `get_db` bằng `Depends(get_db)`. Dependency tạo một SQLAlchemy `Session` cho từng request, rollback khi exception truyền ra ngoài và luôn đóng phiên. Route ghi dữ liệu bọc phần thay đổi bằng `with session.begin():`; thành công thì commit, lỗi thì rollback. Chỉ DB được chọn nhận kết nối.

Kiểm thử ngoại tuyến dùng SQLite tạm trong bộ nhớ để thử commit, rollback và request kế tiếp. Bộ `infra/tests/check_postgres.py` còn diễn tập cùng luồng session trên PostgreSQL của project Compose tạm, với role ứng dụng và database test riêng.
