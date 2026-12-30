# Rà soát và nghiệm thu DB-001 đến DB-005 · S02

**DONE** · 2026-12-30 · Người kiểm tra và sửa lỗi · Codex · Người duyệt · Người dùng

Mốc trước sửa là `1992352`. Bản sửa được nghiệm thu trong phạm vi năm thẻ cơ sở dữ liệu. [Kế hoạch chính](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#db-001) giữ **30/450 DONE**. OPS-001 là thẻ tiếp theo. NT-02 và G02 chưa xét.

## Phát hiện và kết quả sau sửa

| Thẻ | Vấn đề trước sửa | Bằng chứng sau sửa |
|---|---|---|
| [DB-001](DB-001.md) · L0 tiềm ẩn | Reset chỉ so hai tên khác nhau nên có thể xóa nhầm DB khi đảo cấu hình. Hướng dẫn so phiên bản ngay khi DB test còn trống. | Từ chối tên trùng, tên hệ thống, tên quá dài, tên ngoài cặp, đảo dev/test và mật khẩu migration sai trước khi xóa. Reset đúng đích thay OID test, giữ OID dev. Đã quan sát lỗi lệch phiên bản trước migration và khớp sau migration. |
| [DB-001](DB-001.md) · L2 | Checkout Windows có thể chuyển script sang CRLF. Kiểm tra sẵn sàng bằng socket có thể trúng server tạm khi init. | Ép LF cho Bash, chờ PostgreSQL mở TCP. Hai project độc lập đã khởi động được với cổng loopback do Docker chọn. |
| [DB-002](DB-002.md) · L0 tiềm ẩn | Kiểm tra quyền xóa trước bảng trùng tên ở cả dev/test, nhận mọi lỗi là từ chối quyền. | Hai lượt chạy đồng thời có bảng thử riêng. Bảng cũ giữ giá trị 42. Kiểm tra DDL chỉ chấp nhận SQLSTATE 42501. Các lệnh thử trái quyền nằm trong transaction hoàn tác. |
| [DB-002](DB-002.md) · L1 | Kết nối loopback trong container dùng trust. INSERT trên identity chưa chứng minh quyền sequence. App còn có thể đặt lại số thứ tự. | Hai role dùng SCRAM qua tên dịch vụ. Mật khẩu sai bị từ chối. App CRUD trên bảng SERIAL, không thể tạo schema, bảng thường/tạm, ALTER, DROP, TRUNCATE hay setval. Đã áp quyền mặc định mới bằng `--grants-only` trên cặp local, không đổi mật khẩu. |
| [DB-003](DB-003.md) · L0 tiềm ẩn | Chọn test nhưng URL có thể trỏ tới dev. Lệnh kiểm tra còn chạy REVOKE, có thể che sai lệch quyền. | Chặn URL sai DB, sai role, thiếu URL, đích không hợp lệ và tham số đổi DB. Kiểm tra tên DB và role thật trước migration. Khi cấp thử TRUNCATE, `current` giữ nguyên lỗi và bộ kiểm quyền phát hiện được. Thu hồi xong kiểm lại đạt. |
| [DB-004](DB-004.md) · L1 | Admin có thể dùng toán tử khi app không có quyền. Lỗi SQL có thể làm script dừng trước thông báo cho DB còn lại. | Kiểm tra theo quyền app, thử hai khoảng cách 0 và 5. Khi chỉ test mất quyền thực thi, dev PASS và test BLOCKED. Sai mật khẩu trả 1, thiếu khả năng vector trả 2. |
| [DB-005](DB-005.md) · L2 | Diễn tập từng ghi bảng thử vào nguồn, chỉ so một dòng kiểm chứng và bỏ chủ sở hữu, quyền đối tượng khi phục hồi. | Dump trực tiếp từ nguồn, phục hồi trong một transaction vào DB mới. Đối chiếu OID nguồn, marker, tên bảng, chủ sở hữu và SHA-256 của dữ liệu đã sắp thứ tự. Ba dòng mẫu có Unicode, NULL và nội dung lặp vẫn nguyên vẹn. Làm hỏng archive sau bước đọc danh sách khiến restore báo lỗi. Cả hai nhánh đều dọn DB và file tạm. |

Các mức độ trên mô tả rủi ro của bản cũ. Không ghi nhận mất dữ liệu. Trong lần rà soát này chỉ reset và diễn tập phục hồi ở project tạm. PostgreSQL local giữ OID dev `16384`, test `16717`, cùng `db003_baseline`. Sau kiểm thử chỉ còn volume IntentShop gốc `intentshop-s02_postgres_data`.

## Kiểm chứng có thể chạy lại

Dùng [hướng dẫn PowerShell](../../../infra/README.md) và [bộ kiểm tra tích hợp](../../../infra/tests/check_postgres.py). Hai lượt chạy dưới đây dùng tên DB tùy chỉnh, mỗi lượt tạo project Compose với tên ngẫu nhiên. Thời gian ghi nhận trên máy này gồm dựng và dọn môi trường.

| Lượt | Kết quả |
|---|---|
| PostgreSQL 17.12 Alpine mặc định | 5/5 nhóm đạt trong 45,727 giây. Phát hiện thiếu file pgvector trên cả hai DB. |
| PostgreSQL 17 Bookworm kèm pgvector 1.0.0 | 5/5 nhóm đạt trong 59,258 giây. Đã thử chưa bật, dùng được và thiếu quyền thực thi. |
| Hồi quy ngoại tuyến từ IntentShop-Gemini | `python -m unittest -q test_api test_phase1` đạt 51/51, gồm 17 ca hồ sơ. |
| Kiểm tra hạ tầng | `pip check`, Compose config, kiểm tra cú pháp riêng từng tệp bằng `bash -n` cho 8 script và 1 thư viện dùng chung đều đạt. |
| Alembic | Chạy lại upgrade giữ OID bảng. Downgrade test về base rồi nâng lại thành công. Kiểm tra head, drift và SQL offline đạt trên cả hai đích local. |

Lần đầu thử mật khẩu sai, psql trả mã 2 trùng mã pgvector bị chặn. Sau khi chuẩn hóa lỗi đăng nhập thành 1, hai lượt trên đã chạy lại đầy đủ. Không có thao tác lập chỉ mục vector.

## Đối chiếu 13 chiều

| Chiều | Trạng thái | Căn cứ |
|---|---|---|
| 1 · Yêu cầu | PASS | Cả năm thẻ đạt tiêu chí, bao gồm cảnh báo trước khi lập chỉ mục. |
| 2 · Mã nguồn | PASS | Bash, Python, Compose, phụ thuộc, diff và cấu trúc plan đã kiểm tra. Giữ nguyên revision đã áp dụng. |
| 3 · Dữ liệu | PASS | So bản phục hồi, phiên bản, OID, tên bảng và dữ liệu thử. |
| 4 · Hợp đồng | PASS | Phân biệt mã 0, 1 và 2 của preflight. Chặn sai cấu hình đích. |
| 5 · Nghiệp vụ | N/A | Năm thẻ chưa tạo bảng sản phẩm, kho hay đơn. |
| 6 · Giao diện | N/A | Kiểm tra từ dòng lệnh. |
| 7 · Quyền | PASS | Phân tách app, migration và admin. Thử cả cấp thừa quyền và sai mật khẩu. |
| 8 · Riêng tư | PASS | Chỉ dùng dữ liệu mô phỏng, không in dữ liệu nguồn, không đưa mật khẩu thật hay archive vào Git. |
| 9 · Đồng thời | PASS | Hai phiên kiểm quyền cùng chạy và giữ bảng có sẵn. |
| 10 · AI | N/A | Chỉ thử phép toán pgvector, không gọi mô hình. |
| 11 · Hiệu năng | PASS | Ghi thời gian hai lượt tích hợp. Chưa đo tốc độ tìm kiếm hay phục hồi ở quy mô lớn. |
| 12 · Phục hồi | PASS | Đã thử thiếu phụ thuộc, hỏng archive, tạo lại test và hoàn tác migration trên DB tạm. |
| 13 · Hồi quy | PASS | Bộ ngoại tuyến và hai lượt tích hợp đạt. Plan và đường dẫn bằng chứng đã đối chiếu. |

**Giới hạn** · Trên image mặc định, việc lập chỉ mục vector vẫn **BLOCKED**. Lượt kiểm tra pgvector thành công chạy ở project độc lập. T01–T34 của ứng dụng vẫn **NOT RUN**. Kiểm tra trang khi DB ngắt và trở lại thuộc [phần tích hợp M02](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#m02).

**Phục hồi nếu bị gián đoạn** · Nếu container bị dừng cưỡng bức, xác định đúng project, DB tạm `db005_restore_*` và thư mục `/tmp/intentshop-db005.*` của phiên đó trước khi dọn. Giữ volume dev/test. Nếu cần hoàn tác bản sửa, hoàn nguyên riêng commit rà soát và đối chiếu lại các quyền mặc định trên sequence. Git không tự cập nhật quyền trong PostgreSQL.

- [x] **Kết luận nghiệm thu** · Đã sửa và kiểm tra lại các lỗi trong phạm vi DB-001–DB-005. Không còn lỗi L0/L1 mở trong phạm vi này.
