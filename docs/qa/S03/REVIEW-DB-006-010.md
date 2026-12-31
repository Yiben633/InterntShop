# Rà soát DB-006 đến DB-010 · S03

**DONE** · 2026-12-31 · Mốc trước sửa `41ca76c` · Người kiểm tra và sửa lỗi · Codex · Người dùng đã nghiệm thu bản sửa

Năm thẻ đã nghiệm thu trước đợt review. Đợt này đã sửa lỗi, bổ sung kiểm thử PostgreSQL còn thiếu của [DB-010](DB-010.md) và đồng bộ biên bản. Người dùng đã nghiệm thu bản sửa ngày 2026-12-31. Giữ 55/450 thẻ DONE trong [kế hoạch M03](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#m03).

## Lỗi đã tái hiện và sửa

| Mã và mức | Cách tái hiện trên bản cũ | Sửa và kết quả chạy lại |
|---|---|---|
| S03-DB-01 · L1 | Đảo tên hai DB tạm rồi chạy `seed-identities.sh dev`. Lệnh báo PASS nhưng dev có 0 tài khoản, test có 3, gồm một admin. Chỉ nhánh test kiểm tra cặp DB. | [Script](../../../infra/scripts/seed-identities.sh) kiểm tra cặp đã khởi tạo trước khi ghi vào cả hai đích. Khi đảo, cả hai đều trả mã 1. Nạp đúng đích giữ nguyên toàn bộ hàng của DB còn lại. |
| S03-DB-02 · L1 | Mở giao dịch, tạo phiên hết hạn ở câu lệnh sau rồi đếm lại trong giao dịch. Điều kiện cũ `expires_at > now()` vẫn trả 1 trên từng DB vì thời điểm tham chiếu còn ở đầu giao dịch. | [Truy vấn dùng chung](../../../apps/api/app/models.py) so với `statement_timestamp()` và lọc theo chủ phiên, dấu thu hồi. Kết quả ca biên là 0. Kiểm tra qua SQLAlchemy ở múi giờ Việt Nam đạt. Lỗi được phát hiện ở truy vấn kiểm thử, chưa có API đăng nhập ở mốc này. |
| S03-DB-03 · L2 | Sau `upgrade head`, cả hai đoạn lệnh trong hướng dẫn vẫn yêu cầu `db003_baseline`. Bộ kiểm tra báo lỗi khi thấy `db009_session_revocation`. | [Hướng dẫn](../../../infra/README.md#quyền-và-migration) dùng `current --check-heads` rồi đối chiếu hai DB. Lệnh từ chối DB tạm ở base và đạt sau khi nâng cấp. Bộ kiểm tra đọc head trực tiếp từ Alembic. |
| S03-DB-04 · L3 | [Sơ đồ danh tính](../../design/ARC-002.md) và phụ lục A dùng `email_norm` trong khi migration và ORM dùng `email_normalized`. | Đồng bộ tên cột trong hai tài liệu và thêm kiểm tra ngoại tuyến. Không đổi cột trong PostgreSQL. |

## Đối chiếu từng thẻ

| Thẻ | Kết quả |
|---|---|
| [DB-006](DB-006.md) | PASS · Ghi đồng thời hai biến thể hoa thường chỉ tạo một tài khoản. Lượt còn lại bị chặn bởi `uq_users_email_normalized`. Đổi email tính lại cột chuẩn hóa. |
| [DB-007](DB-007.md) | PASS · Tài khoản cũ nhận buyer khi nâng cấp. Tạo admin hợp lệ. Tạo seller hoặc sửa thành `Admin` hay NULL bị từ chối. Vai trò buyer ban đầu giữ nguyên. |
| [DB-008](DB-008.md) | PASS · Từ chối phiên thiếu người dùng, người dùng không tồn tại, thiếu hạn dùng và xóa người dùng đang có phiên. Hai phiên đã lưu có một phiên còn hạn. |
| [DB-009](DB-009.md) | PASS · A có hai phiên còn hạn và một đã hết hạn. Sau khi thu hồi một phiên, A còn một và B vẫn có một. Thu hồi lặp không ghi lại. Nâng cấp lặp giữ nguyên dữ liệu. |
| [DB-010](DB-010.md) | PASS · Trên DB sạch, nạp lần đầu tạo đúng ba danh tính. Nạp lại sau khi tạo phiên giữ 3 tài khoản, 3 phiên và 1 phiên còn hiệu lực. Xung đột vai trò ở đầu hoặc cuối lô đều hoàn tác toàn bộ. |

## Kiểm tra 13 chiều

| Chiều | Trạng thái | Căn cứ |
|---|---|---|
| 1 · Yêu cầu | PASS | Đối chiếu từng điều kiện của năm thẻ ở bảng trên. |
| 2 · Mã nguồn | PASS | Ruff, mypy API, Bash, Compose, kiểm tra phụ thuộc và diff đạt. Giữ nguyên các migration đã áp dụng. |
| 3 · Dữ liệu | PASS | Xác minh khóa, ràng buộc, cột sinh, thời hạn, số phiên và từng hàng trước và sau khi nạp lại. Alembic không phát hiện chênh lệch. |
| 4 · Hợp đồng | PASS | Lệnh nạp trả 0 khi thành công, 1 khi sai cặp DB, đăng nhập hoặc vai trò, 2 khi sai tham số. |
| 5 · Nghiệp vụ | PASS | Phân biệt buyer và admin, phiên còn hạn, hết hạn, đã thu hồi và tài khoản khác. |
| 6 · Giao diện | N/A | Năm thẻ chỉ thay đổi tầng dữ liệu. T02 còn NOT RUN, chờ phần tích hợp M03. |
| 7 · Quyền | PASS | Tài khoản DB của ứng dụng ghi dữ liệu, bị từ chối tạo bảng. Tài khoản migration sở hữu bảng. Quyền của người dùng qua HTTP sẽ kiểm tra ở BE-011 đến BE-015 và T02. |
| 8 · Riêng tư | PASS | Tất cả tài khoản thử dùng miền .invalid. Project Compose dùng cấu hình mẫu và volume riêng. |
| 9 · Đồng thời | PASS | Hai kết nối tranh cùng một email và hai tiến trình nạp cùng bộ danh tính đều cho đúng số hàng. |
| 10 · AI | N/A | Các thẻ này không dùng mô hình. |
| 11 · Hiệu năng | PASS | Trên PostgreSQL 17.12 Alpine, thêm 1.000 người, mỗi người 10 phiên vào DB test đã có 3 phiên. Sau ANALYZE, EXPLAIN ANALYZE của truy vấn ORM dùng `ix_sessions_active_user_expiry`, trả đúng 4 hàng cho một người. Thời gian thực thi 0,091 ms trong một lần đo cục bộ, không gồm mạng. |
| 12 · Phục hồi | PASS | Lỗi nạp không để lại hàng mới. Phục hồi bản sao test chứa cả tài khoản và phiên đạt đối chiếu dữ liệu. T01 ngắt và bật lại PostgreSQL đạt. |
| 13 · Hồi quy | PASS | Cả hai cấu hình PostgreSQL và các bộ ngoại tuyến bên dưới đều đạt. |

**Tổng theo chiều** · 11 PASS, 2 N/A, 0 FAIL, 0 BLOCKED, 0 NOT RUN trong phạm vi dữ liệu.

## Chạy lại

Từ gốc kho, dùng [lệnh kiểm thử độc lập](../../../infra/README.md#kiểm-thử-độc-lập) và [các lệnh ngoại tuyến](../../../infra/README.md#kiểm-tra-cấu-trúc-và-phụ-thuộc). Mỗi lượt [kiểm tra PostgreSQL](../../../infra/tests/check_postgres.py) tự dựng và dọn hai DB riêng. Phép đo 10.003 phiên và đối chiếu từ DB sạch được chạy riêng trên project tạm.

| Bộ kiểm tra | Kết quả |
|---|---|
| PostgreSQL 17.12 Alpine | 18/18 trong 109,225 giây |
| PostgreSQL 17 Bookworm kèm pgvector 1.0.0 | 18/18 trong 123,001 giây |
| API, demo ngoại tuyến, hạ tầng, kế hoạch | 35/35, 34/34, 21/21, 24/24 |

**Hoàn tác** · Bản sửa không yêu cầu hạ phiên bản DB. Nếu cần hoàn tác mã, dừng nạp dữ liệu và phục hồi riêng các tệp thay đổi. Nếu nghi đã nạp nhầm, đối chiếu với bản sao trước khi nạp trên DB thử riêng. Không xóa theo email hoặc hạ DB-009 vì có thể làm mất trạng thái thu hồi.

**Đề nghị** · GO trong phạm vi năm thẻ dữ liệu. Không còn lỗi L0/L1 mở trong phạm vi đã thử. NT-03 và G03 chưa xét.

- [x] Người dùng nghiệm thu bản sửa DB-006 đến DB-010 ngày 2026-12-31.
