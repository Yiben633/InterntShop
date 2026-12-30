# Rà soát OPS-001 đến OPS-005

**DONE** · 2026-12-30 · Codex · Người dùng đã nghiệm thu · Windows x64 · Rà soát dựa trên Git `a772d79`

Đã kiểm tra lại năm thẻ, sửa các lỗi tái hiện được và chạy hồi quy. Người dùng đã nghiệm thu bản sửa và OPS-005 ngày 2026-12-30. Tiến độ sau nghiệm thu là 35/450.

## Phát hiện và cách kiểm chứng

| Thẻ | Vấn đề | Kết quả sau sửa |
|---|---|---|
| [OPS-001](OPS-001.md) | Lệnh khởi tạo chỉ nhận diện symlink, có thể bỏ qua junction trên Windows. Khi tạo dở bị lỗi, lệnh có thể xóa cả tệp đánh dấu vừa được người khác ghi thêm. | Kiểm tra liên kết trước khi ghi. Chỉ dọn đúng tệp rỗng vừa tạo. Thử junction và giả lập lỗi ghi ở `data/` sau khi thay đổi nội dung `apps/.gitkeep`. Cả 6 ca đạt. |
| [OPS-002](OPS-002.md) | Khi thử bằng chuỗi giả, thông báo lỗi in lại khóa. Lặp khai báo và để trống dòng cuối còn khiến kiểm tra báo đạt. | Từ chối biến trùng, thiếu, thừa hoặc sai giá trị. Báo vị trí lỗi, giữ kín nội dung. Kiểm cả hai mẫu, 16 đường dẫn Git và tệp cục bộ đã lọt vào chỉ mục hay chưa. 4 ca đạt. |
| [OPS-003](OPS-003.md) | Hồi quy DB-003 lỗi 1/17 vì mất khai báo `psycopg[binary]`. Môi trường trong kho còn `anyio` 4.16.0. Trình khởi động có thể bỏ qua thay đổi phụ thuộc sau lần cài đầu. Trình chạy test nạp cấu hình máy trước khi giả lập. | Khôi phục extra và ghim gói binary cùng phiên bản. Đồng bộ `anyio` 4.17.0. Trình khởi động đối chiếu yêu cầu mỗi lần chạy. Kiểm tra với pip ngoại tuyến và dừng ở bước đồng ý. Trình kiểm thử tắt dotenv, xóa khóa trong tiến trình con và chặn socket Internet, ngoại trừ cặp socket nội bộ của asyncio. |
| [OPS-004](OPS-004.md) | Git lưu LF còn Windows từng dùng CRLF. Cùng nội dung cho hai mã băm. Cấu hình chỉ kiểm tra tệp trong thư mục tests. | Cố định LF, mở rộng phạm vi kiểm kiểu và kiểm cả khai báo thư viện. Hai lượt cài trong thư mục tạm giữ nguyên từng byte của lockfile. Thử lỗi kiểu ở gốc dự án web nhận TS2322. Đổi TypeScript sang 5.9.2 trong bản tạm khiến npm từ chối cài. |
| [OPS-005](OPS-005.md) | Đổi riêng cổng Docker để lại bốn URL ở cổng cũ. Lần thử đầu chỉ so tên volume và chưa có dịch vụ thứ hai xác nhận kết nối qua mạng Compose. | [Mẫu](../../../infra/.env.example) dùng chung `POSTGRES_PORT`. Alembic từ chối URL cục bộ lệch cổng. Dịch vụ `db-check` xác minh tài khoản app qua mạng Compose. Đọc lại được hàng thử sau khi đổi cổng và tạo lại container. |

## Kết quả chạy lại

| Bộ kiểm tra | Kết quả |
|---|---|
| CPython 3.12.13 và 3.14.5 | Hai môi trường sạch khớp 24 gói trong [requirements.txt](../../../IntentShop-Gemini/requirements.txt). `pip check` đạt. Psycopg dùng binary. Môi trường dự án cũng khớp đủ 24 gói. |
| Mỗi phiên bản Python | 12/12 hạ tầng, 17/17 hồi quy Phase 1 và DB, 34/34 API ngoại tuyến. Tổng 63/63 mỗi phiên bản. |
| Node 24.18.0, npm 11.16.0 | [Kiểm tra lockfile](../../../infra/tests/check_web_lock.py) đạt. SHA-256 với LF là `CAB6270725C37345158B74A1E61428373B561334B49B9F1E08BF9C5D9D097C04`. |
| [Kiểm tra tích hợp](../../../infra/tests/check_postgres.py) | PostgreSQL 17.12 Alpine đạt 6/6 trong 87,132 giây. pgvector 1.0.0 trên PostgreSQL 17 đạt 6/6 trong 83,780 giây. Mỗi lượt dùng project và volume riêng. |

Chạy các lệnh trong [hướng dẫn môi trường](../../../infra/README.md) từ gốc kho. Dùng từng Python để tạo môi trường rỗng, cài `IntentShop-Gemini/requirements.txt` rồi chạy thêm các lệnh sau với Python của môi trường đó.

~~~powershell
python -m pip check
python -B -m unittest discover -s infra/tests -v
python -B -m unittest discover -s IntentShop-Gemini -p test_phase1.py -q
python -X utf8 -B infra/tests/run_offline_api.py
python -B IntentShop-Gemini/check_traceability.py
python -B IntentShop-Gemini/check_split.py self-test
~~~

## Đối chiếu 13 chiều

| Chiều | Kết quả | Bằng chứng và giới hạn |
|---|---|---|
| 1 · Yêu cầu | PASS | Có kiểm tra lại từng tiêu chí OPS-001 đến OPS-005. |
| 2 · Mã nguồn | PASS | Ruff, TypeScript, cấu hình Compose và kiểm tra bản vá đạt. |
| 3 · Dữ liệu | PASS | Bảo toàn tệp có sẵn, hàng thử và phiên bản schema. |
| 4 · Hợp đồng | PASS | Mẫu bốn biến, phiên bản hai hệ phụ thuộc, cổng host và đích kết nối đã đối chiếu. |
| 5 · Nghiệp vụ | N/A | Không sửa nghiệp vụ giỏ, tồn kho hay đơn hàng. |
| 6 · Giao diện | N/A | Phạm vi là công cụ dựng môi trường. |
| 7 · Quyền | PASS | Kiểm tra app và migration, từ chối mật khẩu sai, không cấp tài khoản quản trị cho db-check. |
| 8 · Riêng tư | PASS | Thử lỗi mẫu bằng chuỗi giả, kiểm đầu ra và Git. Không gọi Gemini. |
| 9 · Đồng thời | PASS | Thử ghi trong lúc khởi tạo, chiếm cổng thật và kiểm quyền song song trên DB tạm. |
| 10 · AI | PASS | Kiểm cấu hình, thiếu khóa và dự phòng bằng bộ API ngoại tuyến. Chất lượng mô hình thật ngoài phạm vi. |
| 11 · Hiệu năng | PASS | Ghi thời gian hai lượt DB để tham khảo. Chưa đo tải ứng dụng. |
| 12 · Phục hồi | PASS | Lỗi ghi, cài lặp, từ chối lệch phiên bản, đổi cổng và phục hồi DB tạm. |
| 13 · Hồi quy | PASS | Hai phiên bản Python, hai cấu hình DB, kiểm tra Q01–Q10, chia tập và kế hoạch đạt. |

**Tổng** · 11 PASS, 2 N/A. Các ca T01–T34 trên ứng dụng đầy đủ vẫn NOT RUN. Phần ghép Compose hiện kiểm tra PostgreSQL và dịch vụ kiểm tra kết nối. API và web của M02 còn ở các thẻ tiếp theo.

**Hoàn tác** · Khôi phục các tệp thay đổi theo từng thẻ và đồng bộ lại phụ thuộc theo phiên bản tương ứng. Trước khi quay lại mẫu DB cũ, đối chiếu bốn URL với cổng đang dùng. Giữ volume thật và tệp cấu hình cá nhân.

**Biên bản nghiệm thu** · Người dùng đã nghiệm thu bản sửa OPS-001 đến OPS-005 và OPS-005 ngày 2026-12-30. Chưa mở BE-001.
