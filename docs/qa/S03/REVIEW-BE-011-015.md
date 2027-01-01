# Rà soát BE-011 đến BE-015 · S03

**DONE** · 2027-01-01 · Codex kiểm tra và sửa trên mốc `4c10278` · Người dùng nghiệm thu bản sửa

Cả 20 mục đã tích trên năm thẻ đều có biên bản gốc và xác nhận của người dùng. Bảng dưới đối chiếu lại yêu cầu, kết quả cần đạt và hồi quy của mỗi thẻ. Kết quả chạy bù thay cho phần chưa kiểm chứng ở thời điểm nghiệm thu, giữ nguyên lịch sử từng lần. Tiến độ [M03](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#m03) vẫn là 65/450.

## Đối chiếu từng thẻ

| Thẻ và ngày nghiệm thu gốc | Yêu cầu và kết quả sau sửa | Hồi quy và trạng thái sau xử lý |
|---|---|---|
| [BE-011](BE-011.md) · 2026-12-31 | PASS · Với `auto`, HTTP trực tiếp không đặt Secure và HTTPS có Secure. Với `always`, API HTTP sau proxy vẫn đặt Secure. | A, B và admin nhận cookie HttpOnly, SameSite=Lax, Path `/`. Logout xóa cookie, hồ sơ tiếp theo trả 401. Cấu hình sai trả 500 chung, không tạo hoặc thu hồi phiên. |
| [BE-012](BE-012.md) · 2026-12-31 | PASS sau sửa · Thiếu, lặp, khác nguồn hoặc sai cú pháp trả 403 `CSRF_VALIDATION_FAILED`. | Register không ghi user, login không cấp phiên, logout giữ phiên đang hoạt động. Cùng nguồn qua HTTPS dùng được cho cả ba tài khoản. |
| [BE-013](BE-013.md) · 2027-01-01 | PASS sau sửa · Năm lượt sai trả 401. Lượt kế trả 429 `RATE_LIMITED`, có `Retry-After`, không phát cookie. | Đồng hồ thử ở giây 899,5 còn chờ 1 giây. Đủ 900 giây đăng nhập được. Đổi địa chỉ client tách hạn mức. Cùng danh tính Unicode dùng chung hạn mức. Lỗi lưu phiên trả 503 và giải phóng chỗ. |
| [BE-014](BE-014.md) · 2027-01-01 | PASS · Khách, cookie sai, phiên hết hạn hoặc bị thu hồi nhận 401. A và B nhận 403 `FORBIDDEN`. Admin nhận 200. | Header tự khai quyền không thay được quyền trong DB. Hạ quyền admin trong DB thử, giữ cookie cũ, yêu cầu kế tiếp nhận 403 và hồ sơ trả buyer. |
| [BE-015](BE-015.md) · 2027-01-01 | PASS · JSON thêm `role` kể cả buyer, `ROLE`, `is_admin` hoặc `permissions` nhận 422 trước khi gọi DB và hàm băm. | Đăng ký lại hợp lệ trả 201 và lưu buyer, kể cả khi URL và header tự khai admin. Gửi lại trường quyền khi đã đăng nhập không đổi hồ sơ. Buyer vẫn nhận 403 ở API quản trị. |

## Lỗi đã tái hiện và sửa

| Mã · mức | Quan sát trước sửa | Thay đổi và bằng chứng chạy lại |
|---|---|---|
| S03-11 · L1 · BE-012 | Bộ phân tích URL bỏ qua một số dấu phân cách rỗng và tab. Ca có Origin sai vẫn tạo một user SQLite. Hai Host trùng nhau cũng cho logout trả 204. | [Kiểm tra nguồn](../../../apps/api/app/security.py) kiểm toàn bộ chuỗi, số lượng Origin và Host, scheme, tên máy và cổng. Ca sai trả 403. Ca hợp lệ dùng cổng mặc định, chữ hoa hoặc IPv6 đã đạt. Kiểm tra lại cả ba thao tác bằng PostgreSQL. |
| S03-12 · L1 · BE-013 | Với đuôi chữ Hy Lạp `AΣ`, Python và PostgreSQL chuyển chữ thường khác nhau. Ca cô lập đặt ngưỡng 1, đăng nhập lại cùng tài khoản bằng email đã chuẩn hóa nhận 200 thay vì 429. | [Đăng nhập](../../../apps/api/app/api/v1/auth.py) lấy kết quả `lower()` của DB cho email ngoài ASCII trước khi tính khóa. Cả hai cấu hình DB đều trả 429. Kiểm tra ngưỡng mặc định 5 lần chạy riêng và đạt. |
| S03-13 · L1 · BE-013 | Khi giới hạn còn hai khóa thử, khóa thứ ba có thể đẩy khóa còn hạn ra ngoài. Một lượt thành công quá muộn cũng có thể xóa lỗi của cửa sổ mới. | [Bộ đếm](../../../apps/api/app/login_rate_limit.py) giữ các khóa còn hiệu lực và chỉ chấp nhận kết quả của lượt đang chờ. Khi đầy, thời gian chờ tính theo khóa đầu tiên dự kiến hết hạn. Ca thu nhỏ xác nhận còn 890 giây sau 10 giây, sau đó nhận khóa mới. |
| S03-14 · L2 · hợp đồng | OpenAPI thiếu Origin bắt buộc. ARC-004 ghi 429 ở đăng ký dù chỉ login có hạn mức. Phép so đường dẫn đọc `/admin/access-check` thành `/admin/access`. | Đã sửa OpenAPI ba tuyến, [ARC-004](../../design/ARC-004.md) và [kiểm thử Phụ lục A](../../../IntentShop-Gemini/test_phase1.py). Xác nhận đủ đường dẫn, yêu cầu header và mã lỗi. |
| S03-15 · L2 · kiểm thử | Trên Windows, khi chạy song song, bước dọn `server.log` tạm gặp WinError 32 do tệp chưa được nhả. | [Kiểm tra Uvicorn](../../../apps/api/tests/check_server.py) chờ tối đa 3 giây khi gặp đúng lỗi này. Lỗi khác vẫn được báo. Đã bổ sung ca từ chối logout sai nguồn và khách tự khai quyền qua HTTP thật. |

## Kiểm tra trình duyệt và 13 chiều

Chromium Headless dùng hồ sơ tạm, trang thử cùng nguồn và proxy HTTPS cục bộ chuyển tiếp Host và scheme tới Uvicorn. Chứng chỉ chỉ dùng cho lần thử. Mỗi cấu hình cookie chạy trong một project PostgreSQL cô lập. Từ trang thử, gọi API tuần tự bằng trình duyệt, không tự gắn cookie. Khách gọi tuyến admin, thử đăng ký kèm quyền, rồi chạy đăng ký và đăng nhập A, B, tiếp theo là admin tạo sẵn. Mỗi tài khoản đọc hồ sơ, gọi tuyến admin, đăng xuất rồi đọc lại hồ sơ. Cuối cùng chạy năm lần sai và một lần bị giới hạn.

Cả `auto` và `always` đạt 26/26 yêu cầu mỗi lượt. Mỗi lượt có 15 POST với Origin đúng và 6 phản hồi cấp hoặc xóa cookie đúng thuộc tính. JavaScript không đọc được cookie phiên. Trình duyệt gửi cookie khi đọc hồ sơ và ngừng gửi sau khi đăng xuất. Lần thử đầu bị timeout sau 18 phản hồi do bộ chạy chưa đọc luồng log của tiến trình con. Đã chuyển đầu ra sang tệp tạm và chạy lại từ đầu. Đoạn chạy Chromium là phép thử tại chỗ, không thuộc bộ tự động trong kho.

| Chiều | Kết quả | Căn cứ |
|---|---|---|
| 1 · Yêu cầu | PASS | Đối chiếu từng mục của BE-011 đến BE-015 ở trên. |
| 2 · Mã nguồn | PASS | Ruff và mypy đạt. Không đổi migration. |
| 3 · Dữ liệu | PASS | Đối chiếu users, sessions, role và thời điểm thu hồi trên PostgreSQL thường và pgvector. |
| 4 · Hợp đồng | PASS | Kiểm tra Origin, SessionCookie, mã lỗi, X-Request-ID, Retry-After và đường dẫn đầy đủ. |
| 5 · Nghiệp vụ | PASS | Chỉ tạo buyer, kiểm quyền hiện tại, đăng xuất và đăng nhập tài khoản khác. |
| 6 · Giao diện | NOT RUN | UI-006 đến UI-010 chưa xây. T02 và INT-001 còn chờ giao diện tài khoản thực tế. |
| 7 · Quyền | PASS | Khách 401, A và B 403, admin 200. Phiên vừa hạ quyền nhận 403. |
| 8 · Riêng tư | PASS | Không thấy email, mật khẩu thử hoặc cookie phiên trong access log. Thông báo lỗi có mã tra cứu. |
| 9 · Đồng thời | PASS | 20 lượt giữ chỗ cùng khóa, chỉ 5 được nhận. Có ca trùng đăng ký, nhiều phiên, logout đồng thời và kết quả trả muộn. |
| 10 · AI | N/A | Luồng tài khoản không gọi mô hình. |
| 11 · Hiệu năng | PASS | Đo từ proxy tới API ở lượt `auto`. Trung vị đăng nhập thành công 171,53 ms (3), đọc hồ sơ 17,49 ms (3), logout 20,78 ms (3). Một phản hồi 429 mất 6,93 ms. Mẫu cục bộ nhỏ, chưa đánh giá tải sản xuất. |
| 12 · Phục hồi | PASS | Dừng DB thử, tuyến quản trị trả 503. Bật lại, cùng cookie buyer nhận 403, hồ sơ đúng chủ, logout thành công. Kiểm tra hết hạn và lỗi commit. |
| 13 · Hồi quy | PASS | Các bộ dưới đây đạt. Kế hoạch và biên bản liên kết đúng. |

**Tổng theo chiều** · 11 PASS, 1 NOT RUN, 1 N/A, 0 FAIL, 0 BLOCKED.

## Chạy lại

Windows, Python 3.14.5, dữ liệu tổng hợp. Dùng `IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B` từ gốc kho với các đối số trong bảng. [Bộ DB](../../../infra/tests/check_postgres.py) tạo và dọn project Compose riêng.

| Đối số hoặc công cụ | Kết quả |
|---|---|
| `-m unittest discover -s apps/api/tests -q` | 62/62 |
| `infra/tests/check_postgres.py -q` | PostgreSQL 17.12 Alpine 30/30 trong 117,845 giây |
| Cùng lệnh, đặt `REVIEW_PGVECTOR=1` trong tiến trình riêng | PostgreSQL 17 Bookworm kèm pgvector 1.0.0, 30/30 trong 130,050 giây |
| `apps/api/tests/check_server.py` | Uvicorn CLI 6/6 và ứng dụng khởi tạo sẵn 8/8, phản hồi khớp log |
| `-m unittest discover -s infra/tests -q` | 21/21 |
| `infra/tests/run_offline_api.py` | 34/34 |
| `-m unittest discover -s IntentShop-Gemini -p test_phase1.py -q` | 24/24 |
| `-m ruff check apps/api infra/tests/check_postgres.py IntentShop-Gemini/test_phase1.py` và `-m mypy apps/api` | PASS |
| `check.py`, `check_traceability.py`, `check_split.py self-test` trong IntentShop-Gemini | PASS · 65/450, Q01–Q10 khớp, T02 vẫn NOT RUN |

## Quyết định

**Nghiệm thu bản sửa** · Người dùng nghiệm thu ngày 2027-01-01 và chấp nhận GO cho BE-011 đến BE-015. Không còn lỗi L0/L1 đã phát hiện chưa sửa. Kiểm thử UI-006 đến UI-010, T02 và INT-001 vẫn chưa chạy. NT-03 và G03 chưa mở. UI-006 là thẻ tiếp theo.

**Giới hạn** · Bộ đếm trong bộ nhớ của từng tiến trình mất khi khởi động lại. Khi đủ 10.000 cặp còn hiệu lực, cặp mới cũng có thể nhận 429 cho tới khi có chỗ trống. Kiểm tra giới hạn dung lượng bằng cấu hình thu nhỏ. Trước khi chạy nhiều worker cần bộ đếm chia sẻ.

**Hoàn tác** · Nếu phải lùi thay đổi, phục hồi riêng mã, kiểm thử và hợp đồng bị ảnh hưởng từ mốc trên, chạy lại các ca lỗi và chặn phát hành nếu tái hiện. Không cần thay schema hoặc khôi phục phiên đã thu hồi.
