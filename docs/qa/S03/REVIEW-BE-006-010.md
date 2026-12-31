# Rà soát BE-006 đến BE-010 · S03

**DONE** · 2026-12-31 · Người kiểm tra và sửa · Codex · Mốc trước sửa `8bd268f` · Người dùng đã nghiệm thu bản sửa

Năm thẻ đã DONE. Bản sửa giữ tiến độ [60/450](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#be-006). Đã chạy bù luồng đăng nhập, đăng xuất và đọc lại hồ sơ từng hoãn ở BE-006 đến BE-009.

## Phát hiện và bằng chứng sửa

| Mã · mức | Tái hiện trên bản cũ | Kết quả sau sửa |
|---|---|---|
| S03-BE-01 · L1 | Với một hàng thử có hash là chuỗi rỗng, giả lập phép xác minh hash dự phòng trả đúng. API cấp phiên vì chỉ kiểm tra giá trị NULL sau khi xác minh. | Từ chối nếu thiếu hash thật, kể cả khi phép xác minh dự phòng trả đúng. Ca cô lập nhận 401, không có cookie và 0 phiên. Đây là phép thử với dữ liệu tổng hợp và hàm giả lập. |
| S03-BE-02 · L1 | Đăng ký địa chỉ có chữ İ hoặc cụm AΣ ở phần trước @ trên PostgreSQL. Dùng lại chính địa chỉ và mật khẩu đó nhận 401. Python và DB chuyển chữ thường khác nhau. | Tra cứu dùng `lower()` trong DB như cột sinh. Đăng nhập và đọc đúng chủ tài khoản đạt trên PostgreSQL. Ca SQLite với chữ hoa tiếng Việt và mật khẩu có khoảng trắng cũng đạt. |
| S03-BE-03 · L2 | Đăng ký với một ký tự thay thế Unicode đứng riêng trong mật khẩu JSON nhận 500. Dữ liệu có tên hiển thị kèm địa chỉ được tự rút gọn thành một email. | Hai tuyến chỉ nhận địa chỉ trực tiếp và mật khẩu biểu diễn được bằng UTF-8. Lỗi 422 trỏ đến đúng một trường, không mở DB. Mật khẩu hợp lệ được giữ nguyên. |
| S03-BE-04 · L2 | Nạp danh tính DB-010 rồi đăng nhập bằng địa chỉ mẫu. Miền dành riêng bị chặn với 422. Ca cũ chỉ dùng một email thông thường không có hash. | Đăng nhập nhận dạng định danh mẫu trên miền `intentshop.invalid`. A, B và admin chưa có hash đều nhận 401 như các thông tin đăng nhập sai. Miền mẫu vẫn bị từ chối khi đăng ký. |
| S03-BE-05 · L2 | Dùng trigger thử từ chối ghi vào bảng người dùng. API báo 409 như email trùng. | Chỉ xử lý xung đột tại `email_normalized`. Lỗi ràng buộc khác được hoàn tác và nhận 500 chung, không lộ chi tiết. Hai đăng ký đồng thời có đúng một 201, một 409 và một người dùng. |
| S03-BE-06 · L2 | Thêm một dấu gạch nối sai vị trí vào cookie hợp lệ. Bộ đọc UUID chấp nhận chuỗi đó, hồ sơ vẫn trả 200. | Hồ sơ và đăng xuất dùng cùng bộ đọc định dạng do login cấp. Cookie sai nhận 401 khi đọc và không thu hồi phiên gốc khi đăng xuất. |
| S03-BE-07 · L2 | Bỏ cấu hình DB. Cả đầu vào thiếu trường và thao tác không có cookie đều bị chặn bằng 500 trước khi kiểm tra. | Kiểm tra đầu vào trước khi mở DB. Khi không có cookie, hồ sơ nhận 401 và logout nhận 204. Khi thực sự cần DB nhưng mất kết nối, trả 503 `DEPENDENCY_UNAVAILABLE`, có mã tra cứu. |
| S03-BE-08 · L2 | So với [ARC-004](../../design/ARC-004.md), logout trả 200 kèm JSON, trùng email dùng `CONFLICT`, sai thông tin đăng nhập dùng `UNAUTHENTICATED`. OpenAPI thiếu cơ chế cookie. | Logout trả **204 với thân rỗng**. Trùng email trả 409 `EMAIL_EXISTS`, đăng nhập sai trả 401 `INVALID_CREDENTIALS`. Hồ sơ thiếu phiên vẫn trả 401 `UNAUTHENTICATED`. OpenAPI mô tả cookie, 204 và 503. |

## Đối chiếu 13 chiều

| Chiều | Kết quả | Bằng chứng |
|---|---|---|
| 1 · Yêu cầu | PASS | [BE-006](BE-006.md) kiểm dữ liệu, [BE-007](BE-007.md) tạo buyer, [BE-008](BE-008.md) cấp phiên, [BE-009](BE-009.md) đọc hồ sơ, [BE-010](BE-010.md) thu hồi. |
| 2 · Mã nguồn | PASS | Ruff, mypy API và demo, phụ thuộc và kiểm tra diff đạt. |
| 3 · Dữ liệu | PASS | Argon2id xác minh được, khóa email duy nhất, thời hạn 12 giờ theo đồng hồ DB. Phiên hết hạn không bị ghi thêm dấu thu hồi. Không đổi migration. |
| 4 · Hợp đồng | PASS | [API](../../../apps/api/README.md#tài-khoản-và-phiên) trả đúng mã, trường công khai, cookie và request ID. Đã kiểm OpenAPI và thân rỗng của 204. |
| 5 · Nghiệp vụ | PASS | Từ đăng ký đến đăng nhập, đọc hồ sơ, đăng xuất và đọc lại nhận 201 → 200 → 200 → 204 → 401. Gửi lại cookie cũ vẫn bị từ chối. |
| 6 · Giao diện | NOT RUN | Chưa có màn hình tài khoản. Ca T02 còn chờ kiểm tra trình duyệt và quyền quản trị ở M03. |
| 7 · Quyền | PASS | Trong các tuyến hiện có, khách nhận 401 ở hồ sơ. B dùng lại trình khách của A sau đăng xuất và chỉ thấy hồ sơ B. Hồ sơ admin thử trả đúng vai trò. Payload đăng ký tự gán quyền bị từ chối. |
| 8 · Riêng tư | PASS | 40 phản hồi HTTP khớp 40 log có request ID riêng. Không tìm thấy email, mật khẩu hoặc mã phiên thử trong log. Hồ sơ chỉ đọc và trả `id`, `email`, `role`. |
| 9 · Đồng thời | PASS | Đăng ký trùng đồng thời, hai thiết bị của A và hai lượt logout đồng thời. Phiên thứ hai còn hoạt động sau lần logout thứ nhất. Logout lặp giữ thời điểm thu hồi ban đầu. |
| 10 · AI | N/A | Các tuyến này không gọi mô hình. |
| 11 · Hiệu năng | PASS | Đo cục bộ 40 yêu cầu HTTP tuần tự qua Uvicorn và PostgreSQL tạm. Xem số đo dưới đây. |
| 12 · Phục hồi | PASS | Gây lỗi trước commit ở ba thao tác ghi, kiểm tra hoàn tác và thử lại. Dừng PostgreSQL thật trong project thử, bốn tuyến cần DB đều trả 503. Sau khi bật lại, phiên cũ còn đọc được, logout lại thành công và hồ sơ nhận 401. |
| 13 · Hồi quy | PASS | Hai cấu hình PostgreSQL, API, demo và các kiểm tra liên quan đạt. |

**Tổng theo chiều** · 11 PASS, 1 NOT RUN, 1 N/A, 0 FAIL, 0 BLOCKED. Chưa có quyết định nghiệm thu bản sửa. Các bước cấu hình cookie, CSRF, hạn mức và quyền quản trị thuộc BE-011 đến BE-015.

## Kiểm thử và cách chạy lại

Windows, Python 3.14.5, dữ liệu tổng hợp. Mỗi lượt [kiểm tra PostgreSQL](../../../infra/tests/check_postgres.py) tự dựng và dọn project Compose riêng. Các lệnh dưới đây chạy từ gốc kho bằng Python trong `IntentShop-Gemini/.venv`.

| Lệnh hoặc phép kiểm | Kết quả |
|---|---|
| `python -X utf8 -B -m unittest discover -s apps/api/tests -q` | 49/49 |
| `python -X utf8 -B infra/tests/check_postgres.py` | PostgreSQL 17.12 Alpine, 24/24 trong 136,821 giây |
| Cùng lệnh với `REVIEW_PGVECTOR=1` trong tiến trình riêng | PostgreSQL 17 Bookworm kèm pgvector 1.0.0, 24/24 trong 153,650 giây |
| `python -X utf8 -B apps/api/tests/check_server.py` | 4 phản hồi CLI và 6 phản hồi ứng dụng tạo sẵn khớp log |
| `python -X utf8 -B infra/tests/run_offline_api.py` | 34/34 |
| `python -X utf8 -B -m unittest discover -s infra/tests -q` | 21/21 |
| `python -X utf8 -B -m unittest discover -s IntentShop-Gemini -p test_phase1.py -q` | 24/24 |
| `check.py`, `check_traceability.py`, `check_split.py self-test` trong `IntentShop-Gemini` | PASS · 60/450, BE-011 TODO, Q01–Q10 khớp. T02 vẫn NOT RUN. |

Kiểm tra kế hoạch lần đầu tính nhầm ô chờ nghiệm thu bản sửa vào checklist DB-010. Đã chuyển ô sang phần chung M03, sau đó kiểm tra kế hoạch và cả 24 ca Phase 1 đều đạt.

Đo riêng qua HTTP loopback với năm tài khoản tạo bằng API. Trước khi đăng nhập, gán vai trò admin cho tài khoản cuối trong DB thử. Mỗi lượt đăng ký, đăng nhập, đọc hồ sơ bốn lần, đăng xuất rồi đọc lại một lần. Trung vị lần lượt là 167,80 ms (5), 164,78 ms (5), 17,30 ms (20), 20,01 ms (5) và 4,28 ms (5). Tất cả nhận đúng trạng thái dự kiến. Phép đo này chỉ phản ánh lần chạy cục bộ, chưa đánh giá tải sản xuất.

**Tương thích** · Trong kho chưa có mã web tiêu thụ các tuyến này. Client dùng bản cũ cần dừng đọc JSON ở logout và đối chiếu hai mã lỗi mới. Kiểm thử cô lập thay factory tạo phiên DB để đi qua cả cơ chế rollback và đóng phiên của `get_db`.

**Hoàn tác** · Nếu cần, phục hồi riêng mã API, kiểm thử và tài liệu đã đổi từ mốc trước sửa. Không hạ DB hoặc khôi phục phiên đã thu hồi. Tránh đưa lại nhánh xử lý hash trống.

**Nghiệm thu** · Người dùng đã nghiệm thu bản sửa ngày 2026-12-31. GO được chấp nhận trong phạm vi BE-006 đến BE-010. T02 kiểm thử trình duyệt và phân quyền quản trị vẫn NOT RUN, thuộc phần tích hợp UI/BE tiếp theo. Tiến độ giữ 60/450.
