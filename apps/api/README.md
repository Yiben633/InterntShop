# IntentShop API

BE-001 tạo khung FastAPI tại `app.main:app`. Các tuyến ứng dụng dùng tiền tố `/api/v1`. OpenAPI UI ở `/docs` và tài liệu JSON ở `/openapi.json`.

Từ thư mục gốc kho, dùng môi trường đã cài `IntentShop-Gemini/requirements.txt`:

```powershell
IntentShop-Gemini/.venv/Scripts/python.exe -m uvicorn --env-file infra/.env app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000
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

## Tài khoản và phiên

Các tuyến dưới đây dùng tiền tố `/api/v1`. Cả phản hồi thành công và phản hồi lỗi đều đặt `Cache-Control: no-store`. Xem [hợp đồng ARC-004](../../docs/design/ARC-004.md), [kiểm thử tài khoản và phiên](../../docs/qa/S03/REVIEW-BE-006-010.md) và [kiểm thử quyền truy cập](../../docs/qa/S03/REVIEW-BE-011-015.md).

| Yêu cầu | Thành công | Lỗi thường gặp |
|---|---|---|
| `POST /auth/register` | 201 với `id`, `email`, `role=buyer`, `created_at` | 409 `EMAIL_EXISTS` khi trùng khóa email, 422 khi sai dữ liệu hoặc gửi thêm trường role/quyền |
| `POST /auth/login` | 200 với `{"authenticated":true}` và cookie phiên mới | 401 `INVALID_CREDENTIALS` cho email lạ, sai mật khẩu hoặc thiếu hash hợp lệ; 422 khi sai dữ liệu; 429 `RATE_LIMITED` sau ngưỡng thử sai |
| `GET /me` | 200 với đúng `id`, `email`, `role` của chủ phiên | 401 `UNAUTHENTICATED` khi thiếu cookie, cookie sai định dạng hoặc phiên không còn hiệu lực |
| `GET /admin/access-check` | 200 `{"authorized":true,"role":"admin"}` với session admin còn hiệu lực | 401 `UNAUTHENTICATED` nếu không có session hợp lệ; 403 `FORBIDDEN` với buyer |
| `GET /admin/products?page=1&page_size=20` | 200 với `total` và danh sách SKU tăng dần; có cả sản phẩm `active=false`, thông tin nguồn dữ liệu, cổng yêu cầu và thông số laptop đã biết | 401 nếu thiếu session hợp lệ; 403 với buyer; 422 khi phân trang ngoài giới hạn; 503 khi DB chưa sẵn sàng |
| `POST /admin/products` | 201 với bản nháp ẩn, giá 0, version 1 và thông số laptop nếu có; không tạo dòng tồn kho | 409 `SKU_EXISTS`; 422 khi sai danh mục, thông số hoặc gửi trường ngoài schema; 401/403 theo session |
| `PATCH /admin/products/{sku}` | 200 khi sửa giá/thông số, mở bán (`publish=true`) hoặc ẩn (`hide=true`) theo `expected_version`; mở bán yêu cầu giá dương và mã danh mục hợp lệ; ẩn giữ nguyên SKU, tồn và sổ biến động | 409 `VERSION_CONFLICT`; 404 SKU không có; 422 `PUBLISH_REQUIREMENTS_FAILED` nếu thiếu giá hoặc loại hàng; `hide` không được ghép với thay đổi khác |
| `GET /admin/inventory/{sku}` | 200 với mã sản phẩm, SKU, số dư và phiên bản tồn (có thể `null` cho draft chưa khởi tạo kho), tổng delta và toàn bộ sổ biến động theo thời gian tăng dần, kèm `actor_user_id` nullable và `created_at` | 404 `NOT_FOUND` nếu SKU không tồn tại; 401 nếu thiếu phiên; 403 với buyer; 503 khi DB chưa sẵn sàng |
| `POST /admin/inventory/{sku}/adjustments` | 201 với số dư/version mới và movement vừa ghi; yêu cầu `delta` khác 0, `reason` không rỗng, `expected_version`, `Idempotency-Key` và Origin cùng nguồn; actor được lấy từ phiên admin và thời điểm do DB cấp | 422 nếu thiếu/lý do trắng, payload sai hoặc cố gửi actor; 404 SKU lạ; 409 `VERSION_CONFLICT`, `STOCK_CONFLICT`, `INVENTORY_NOT_INITIALIZED` hoặc `IDEMPOTENCY_CONFLICT`; 401/403 theo session |
| `POST /auth/logout` | 204, xóa cookie, không có nội dung để đọc bằng `json()` | Nếu DB không xác nhận được việc thu hồi, API trả 503 và giữ cookie cho lần thử lại |

Admin access check lấy role từ session đang hiệu lực trong DB. Header hoặc field role do client gửi không cấp quyền. Guest và session thiếu, sai định dạng, hết hạn hoặc bị thu hồi nhận 401; buyer nhận 403; admin nhận 200. Các route quản trị tiếp theo cần dùng `require_admin` hoặc `admin_router` trước khi đọc hay thay đổi dữ liệu quản trị.

Các lệnh ghi sản phẩm yêu cầu phiên admin và đúng một `Origin` khớp scheme, host và cổng API.

- Khi tạo nháp, SKU phải dài 1–64 ký tự in được, không có khoảng trắng ở hai đầu, không chứa `/` và không bằng `.` hay `..`. Khi PATCH, mã hóa SKU thành một đoạn đường dẫn URL. Nguồn `V3 Appendix C` luôn đi cùng `is_synthetic=true`.
- Gửi giá VND, phiên bản và thông số GB hoặc gram bằng số nguyên JSON. Các thông số số học tối đa 2.147.483.647 theo cột PostgreSQL. Gửi `publish` hoặc `hide` bằng giá trị boolean `true`. API trả 422 nếu gửi `1` thay cho `true` hoặc gửi `true` thay cho giá.
- Khi có `specifications`, PATCH thay cả bộ thông số. Trường bỏ trống trong bộ mới trở thành `null`. Bỏ hẳn `specifications` để giữ nguyên bộ cũ. Nếu hai tab cùng lưu một phiên bản, một tab nhận 409 `VERSION_CONFLICT` kể cả khi thêm thông số lần đầu.
- Sau khi mất phản hồi hoặc gặp xung đột, tìm lại SKU trong các trang `GET /admin/products` rồi đối chiếu dữ liệu và phiên bản trước khi gửi lại. Mỗi phản hồi lấy `items` và `total` tại cùng một thời điểm. Các lần đọc khác nhau có thể thấy dữ liệu mới.
- `GET /admin/inventory/{sku}` đọc tồn và ledger bằng một truy vấn DB; response không cache. So `ledger_total` với `stock` để kiểm tra sổ; SKU lạ trả 404, còn draft hợp lệ chưa có dòng inventory trả `stock=null`, `inventory_version=null`, `ledger_total=0` và `movements=[]`.
- `POST /admin/inventory/{sku}/adjustments` khóa dòng inventory trước khi kiểm tra version và số lượng; hai lệnh cùng version được xử lý tuần tự, request cũ nhận 409 và không thể làm tồn âm. Chỉ ghi khi lý do có nội dung và khóa idempotency hợp lệ. Actor lấy từ user ID của phiên admin hiện hành, không nhận từ body; `created_at` do PostgreSQL cấp. Gửi lại cùng khóa/nội dung không cộng delta lần hai; khóa đã gắn với adjustment khác trả 409.

Đăng ký chỉ nhận `email` và `password`. Pydantic từ chối mọi trường ngoài schema, gồm `role`, `is_admin` và `permissions`, trước khi mở giao dịch hoặc băm mật khẩu. Câu lệnh tạo user cũng ghi rõ `role=buyer`; response chỉ có role `buyer`. Không có API công khai để nâng role.

Đăng ký và đăng nhập chỉ nhận `email` và `password`. Gửi một địa chỉ email trực tiếp, bỏ tên hiển thị. Mật khẩu phải mã hóa được bằng UTF-8. Đăng ký từ chối chuỗi rỗng hoặc toàn khoảng trắng và giữ nguyên khoảng trắng trong mật khẩu hợp lệ. Server băm bằng Argon2id. Đăng nhập so khớp bằng `lower()` của DB, cùng quy tắc với `users.email_normalized`. Các danh tính mẫu DB-010 trên miền `intentshop.invalid` được nhận diện khi đăng nhập nhưng chưa có mật khẩu và không thể đăng ký trên miền này.

Cookie `intentshop_session` chứa UUID chuẩn do server cấp, có Path `/`, HttpOnly, SameSite=Lax và Secure khi dùng HTTPS. `INTENTSHOP_SESSION_COOKIE_SECURE=auto` (mặc định) theo scheme API nhận được; đặt `always` để bật Secure cố định khi TLS kết thúc ở reverse proxy. Chỉ nhận hai giá trị này; giá trị sai chặn login/logout trước khi thay đổi session. Cookie xóa dùng cùng chính sách. Phiên có hạn 12 giờ theo giờ DB. Đăng xuất chỉ thu hồi phiên hiện tại. Gửi lại yêu cầu, thiếu cookie, cookie sai, phiên hết hạn hoặc đã bị thu hồi đều trả 204. Phiên khác của cùng người dùng vẫn dùng được.

`POST /auth/register`, `/auth/login` và `/auth/logout` yêu cầu đúng một `Origin` khớp scheme, `Host` và cổng của API. Ví dụ, khi gọi `https://shop.example/api/v1/auth/login`, gửi `Origin: https://shop.example`. Dùng tên miền ASCII hoặc Punycode. Cổng mặc định có thể bỏ qua. Thiếu, lặp, khác nguồn hoặc sai cú pháp (kể cả dấu `?`, `#` hay `:` rỗng cuối chuỗi) trả 403 `CSRF_VALIDATION_FAILED` trước khi xác thực hay ghi DB. Không dùng `Referer` thay thế. Các router mới có thao tác thay đổi trạng thái cũng cần gắn dependency `app.security.require_same_origin`.

Trong 15 phút, mỗi cặp email và địa chỉ client có tối đa 5 lượt xác thực sai. Lượt đang xử lý tạm giữ một chỗ. Với email ngoài ASCII, API dùng `lower()` của DB để tính khóa như khi tra cứu tài khoản. Hết chỗ trả 429 `RATE_LIMITED` cùng `Retry-After` tính bằng giây. Đăng nhập thành công xóa các lần sai của cặp này sau khi lưu phiên. Lỗi phụ thuộc trả lại chỗ.

Bộ đếm lưu tối đa 10.000 cặp trong mỗi tiến trình. Khi đầy, cặp mới nhận 429 cho đến khi có chỗ. Khởi động lại tiến trình sẽ mất các bộ đếm. Các worker có bộ đếm riêng. Khi chạy sau proxy, chỉ tin địa chỉ client từ proxy được cấu hình trong Uvicorn.

API và web chỉ nhận một cookie `intentshop_session` đúng định dạng. Nếu tên cookie này lặp lại, kể cả trên nhiều dòng, yêu cầu đọc trả 401 và đăng xuất trả 204 để xóa cookie phía trình duyệt mà không thu hồi nhầm phiên trong DB.

Khi phụ thuộc DB bị gián đoạn, các yêu cầu cần DB nhận 503 `DEPENDENCY_UNAVAILABLE`. Kiểm tra dữ liệu và định dạng cookie diễn ra trước khi mở phiên DB. Việc cấp hoặc xóa cookie cho giao dịch ghi chỉ diễn ra sau commit.

## Nhật ký

Mỗi yêu cầu tạo một dòng JSON trên stderr gồm thời điểm UTC, mức log, sự kiện, mã yêu cầu, phương thức, mẫu đường dẫn, trạng thái và thời lượng tính bằng mili giây. Lỗi 5xx có mức `error`. Mẫu đường dẫn gồm tiền tố phiên bản, ví dụ `/api/v1/health/ready`. Đường dẫn chưa khớp dùng `unmatched`, phương thức lạ dùng `OTHER`.

Log không lấy nội dung yêu cầu, query, cookie, thông tin đăng nhập hay giá trị tham số đường dẫn. API lọc dòng access log ghi URL thô của Uvicorn trong lúc gửi header. Bộ thử `check_server.py` kiểm toàn bộ stdout và stderr khi khởi động bằng lệnh trên và khi tạo ứng dụng trước khi chạy Uvicorn.

## Kết nối DB theo từng yêu cầu

`INTENTSHOP_DB_TARGET` chọn `dev` hoặc `test`, mặc định là `dev`. Đặt hai tên DB riêng biệt trong [cấu hình cục bộ](../../infra/README.md). URL phải có host, cổng hợp lệ, DB đúng đích và tài khoản ứng dụng riêng. Không ghi đè thông tin kết nối qua query. Biến môi trường tiến trình được ưu tiên cả khi thay `${POSTGRES_PORT}` trong `infra/.env`. Đặt `PYTHON_DOTENV_DISABLED=1` để chỉ đọc môi trường tiến trình.

Dùng `Depends(get_db)` để lấy một SQLAlchemy `Session` cho mỗi yêu cầu. Bọc thao tác ghi bằng `with session.begin():` để commit khi thành công và rollback khi lỗi. Dependency luôn đóng phiên. API dùng lại tối đa hai nhóm kết nối theo URL và dọn kết nối nhàn rỗi khi loại URL cũ hoặc dừng ứng dụng.

Xem [biên bản kiểm tra BE-001 đến BE-005](../../docs/qa/S02/REVIEW-BE-001-005.md) để chạy lại các ca giao dịch song song, lỗi và phục hồi trên PostgreSQL tạm.
