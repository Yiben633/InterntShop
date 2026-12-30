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
