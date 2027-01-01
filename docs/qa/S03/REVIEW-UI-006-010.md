# Rà soát UI-006 đến UI-010 · M03

**REVIEW · 2027-01-01** · Codex rà soát từ `7d3c73b`. Người dùng đã nghiệm thu năm thẻ gốc. Bản sửa đã được người dùng nghiệm thu ngày 2027-01-01. Tiến độ giữ 70/450.

**Nghiệm thu bản sửa · DONE.** Không còn lỗi L0 hoặc L1 đã phát hiện chưa xử lý trong năm thẻ. Chưa mở NT-03 hay G03. Kết quả T02 áp dụng cho hồ sơ, phiên và quyền hiện có của M03.

## Đối chiếu danh sách nghiệm thu

Đã đối chiếu 17 mục đánh dấu trong [kế hoạch](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#ui-006). Mỗi thẻ có ba mục kỹ thuật. UI-009 và UI-010 còn có hai dòng xác nhận của người dùng. Ngày duyệt gốc trên cả năm biên bản là 2027-01-01.

| Thẻ | Thực hiện | Điều kiện đạt | Hồi quy |
|---|---|---|---|
| [UI-006](UI-006.md) | PASS · Đăng ký mới trả 201, lưu một buyer, xóa mật khẩu, khóa gửi. Gửi lặp trong cùng lượt chỉ phát một POST. | PASS · Sai email 422 và email trùng 409 giữ mật khẩu. Mật khẩu toàn dấu cách 422 giữ email. Sửa đúng trường gỡ lỗi tương ứng. | PASS · Đăng nhập, mở hồ sơ, đăng xuất 204. Cả khi thiếu cookie và khi dùng lại cookie cũ, `/me` trả 401. |
| [UI-007](UI-007.md) | PASS · Sai mật khẩu trả 401 chung. Sửa lại rồi đăng nhập về đích nội bộ, giữ query và fragment của `next`. | PASS · URL ngoài, đường dẫn rút gọn thành hai dấu gạch chéo đầu và vòng lặp đăng nhập đều về trang chủ. | PASS · Cookie HttpOnly và SameSite=Lax. Back sau đăng xuất về trang đăng nhập, hai trường trống. |
| [UI-008](UI-008.md) | PASS · Khách vào hồ sơ được yêu cầu đăng nhập. A và B thấy vai trò người mua. Admin xác nhận quyền với 200. | PASS · Buyer không có nút quản trị. API từ chối khách 401, buyer 403. Hạ quyền trong DB khi tab đang mở, kiểm tra lại nhận 403 rồi `/me` 200 với buyer. | PASS · Back buộc đọc lại phiên, 401 không trả hồ sơ cũ. |
| [UI-009](UI-009.md) | PASS · Thu hồi phiên admin ngay trong DB thử, thao tác kế tiếp trả 401. Trang ẩn hồ sơ và có liên kết đăng nhập lại. | PASS · Mô phỏng logout 401, 503 và ngắt mạng. Mỗi lần bấm chỉ có một POST. Khi thử lại sau lỗi kết nối, trang đọc trạng thái bằng GET. | PASS · Đăng nhập lại về hồ sơ. Không phát lại lệnh ghi. Quay lại sau logout thật nhận 401. |
| [UI-010](UI-010.md) | PASS · Đổi phiên khi đang kiểm tra quyền. Tab đăng ký mở cùng lúc xóa cả hai trường. | PASS · Trong lúc giữ phản hồi hồ sơ B, tab cũ chỉ có thông báo đang kiểm tra. Theo dõi thay đổi DOM không thấy dữ liệu admin trở lại. Logout 401 muộn của A không làm mất B. | PASS · Xem [T02](#t02) và [ảnh sau Back](artifacts/REVIEW-UI-006-010-back.png). |

## Lỗi và cách kiểm tra lại

| Mức | Hiện tượng trên bản gốc | Bản sửa và kiểm tra lại |
|---|---|---|
| L0 · UI-006/007 | Mở từng biểu mẫu khi tắt JavaScript rồi gửi dữ liệu tổng hợp. Trình duyệt dùng GET, URL có cả hai trường email và mật khẩu. | [Xử lý biểu mẫu](../../../apps/web/components/use-credentials.ts) khóa các trường và nút gửi cho tới khi mã xử lý hoạt động. Hai form khai báo POST. [Kiểm thử HTML ban đầu](../../../apps/web/tests/credential-forms.test.mjs) và Chrome tắt JavaScript đều kiểm tra việc khóa này. |
| L1 · UI-007 | Sau khi rút gọn các đoạn đường dẫn, kết quả trả về từ hàm kiểm tra có thể được trình duyệt hiểu thành địa chỉ ngoài. Đường dẫn đăng nhập có dấu gạch cuối cũng bị bỏ sót. | [Đích đăng nhập](../../../apps/web/lib/safe-return-to.ts) kiểm tra lại pathname đã chuẩn hóa. Kiểm thử hàm và trình duyệt đều về đúng đích. |
| L1 · UI-007 | Với phản hồi giả lập, proxy trả thành công dù thiếu cookie phiên. Nhánh login cũng từng chuyển tiếp cookie cả khi API báo lỗi. | [Proxy](../../../apps/web/lib/registration-bridge.ts) chỉ nhận cookie phiên đúng định dạng và thuộc tính khi 200 có JSON xác nhận đăng nhập. Mẫu sai bị từ chối. Bổ sung chuyển tiếp số giây chờ hợp lệ khi 429. |
| L1 · UI-008 | Sau 403, màn hình vẫn cho kiểm tra quyền admin. Mẫu hồ sơ 200 có ID và email rỗng cũng hiện nút quản trị. | [Hồ sơ](../../../apps/web/components/account-panel.tsx) đọc lại vai trò sau 403, kiểm tra UUID, email có nội dung và vai trò trước khi hiển thị. Mẫu sai hiện nút thử lại. |
| L0 · UI-010 | Sau sự kiện rời trang, DOM vẫn còn hồ sơ. Biểu mẫu đăng ký mở ở tab khác còn cả email lẫn mật khẩu khi đổi phiên. | Dọn trạng thái trước khi trình duyệt lưu trang, xóa biểu mẫu khi đổi phiên và hủy yêu cầu cũ. Đây là quan sát DOM trên dữ liệu thử, chưa có bằng chứng một người dùng thật đã nhìn thấy dữ liệu. |
| L1 · UI-009/010 | Giữ phản hồi logout ở tab A, đăng nhập B ở tab khác rồi trả 401 cho yêu cầu cũ. Hồ sơ B bị thay bằng thông báo hết phiên. | Hủy yêu cầu cũ khi nhận tín hiệu đổi phiên. Sau khi nhả phản hồi muộn, B vẫn ở đúng hồ sơ. Lỗi mạng không còn khẳng định người dùng vẫn đăng nhập khi chưa kiểm tra. |
| L2 · UI-010 | Khi thử phương án dự phòng do không ghi được localStorage, chính tab đăng xuất cũng nhận tín hiệu. Có thêm một GET trước Back và có lúc trang hồ sơ bị thay trong lịch sử. | [Dùng chung kênh trong mỗi trang](../../../apps/web/lib/session-change.ts) để chỉ các tab khác nhận thông báo. [Ca hồi quy](../../../apps/web/tests/session-change.test.mjs) từng đếm một lần tự nhận, sau sửa là 0. |
| L2/L3 · Điều hướng và hiển thị | Trang chính thiếu đường vào hồ sơ. Trên màn hẹp, phần cuối email bị ngắt vì nhãn và nội dung chia nhau chiều ngang. | Thêm liên kết Tài khoản trên thanh điều hướng, xếp nhãn trên giá trị khi màn hình hẹp. |

<a id="t02"></a>

## T02 · A đăng xuất rồi B dùng cùng trình duyệt

**PASS** · Chrome với một hồ sơ trình duyệt mới, Next.js production, FastAPI qua Uvicorn và PostgreSQL 17.12 trên Docker Compose riêng. Ca này dùng API tài khoản thật, không thay phản hồi. Chỉ dùng tài khoản tổng hợp.

1. Đăng nhập A, mở hồ sơ trong hai tab. API quản trị từ chối A với 403.
2. Đăng xuất ở tab đầu nhận 204. Tab cũ gọi `/me`, nhận 401 và xóa hồ sơ. Back ở tab đầu cũng nhận 401. DB ghi nhận phiên A đã thu hồi.
3. Đăng nhập B ngay trong trình duyệt đó. Cả hai tab chỉ hiện B. Gửi lại cookie A vẫn bị từ chối với 401. Cả hai tab đều không có nút quản trị. API quản trị nhận phiên B và trả 403.
4. Từ tab cũ, mở danh mục rồi Back. Trang kiểm tra lại `/me` và nhận 200 của B. Không thấy A. Đã ghi [sổ ca](../../../IntentShop-Gemini/acceptance.csv). Q01 còn chờ T29.

Ảnh bổ sung từ ca chuyển phiên có giữ chậm phản hồi [trong lúc đợi hồ sơ](artifacts/REVIEW-UI-006-010-switch.png) và [sau khi B đăng nhập](artifacts/REVIEW-UI-006-010-buyer.png).

## Đánh giá 13 chiều

| Chiều | Kết quả | Đối chiếu |
|---|---|---|
| 1 · Yêu cầu | PASS | Năm thẻ đã có biên bản và kết quả chạy lại theo từng điều kiện. |
| 2 · Mã nguồn | PASS | Biome, TypeScript, kiểm tra kiểu API, Node và build production. Không đổi migration, phụ thuộc hay schema API. |
| 3 · Dữ liệu | PASS | PostgreSQL thử tách riêng. Đăng ký ghi đúng một buyer, xác minh phiên thu hồi và thay đổi vai trò trực tiếp trong DB thử. |
| 4 · Hợp đồng | PASS | HTTP thật 200, 201, 204, 401, 403, 409, 422. Kiểm tra proxy với 429 và Retry-After, cookie sai, 200 không xác nhận đăng nhập. |
| 5 · Nghiệp vụ | PASS | Đăng ký không tự đăng nhập. Đăng nhập mới cấp phiên, đăng xuất thu hồi phiên, quyền do API xác nhận. |
| 6 · Giao diện | PASS | 360 và 1440 px, không tràn ngang. Tab qua hai trường tới nút, Enter gửi và thử lại. [Admin trên màn hẹp](artifacts/REVIEW-UI-006-010-admin.png) và [thông báo hết phiên](artifacts/REVIEW-UI-006-010-expired.png). |
| 7 · Quyền | PASS | Khách, hai buyer, admin, admin bị hạ quyền và phiên đã thu hồi. |
| 8 · Riêng tư | PASS | Không có trường mật khẩu trên URL trong lượt sau sửa. Kiểm tra dữ liệu lưu trình duyệt và tìm dấu hiệu mật khẩu thử, cookie và email thử trong log tiến trình. Chỉ chụp danh tính tổng hợp. |
| 9 · Đồng thời | PASS | Gửi đăng ký hai lần liên tiếp, nhiều tab cùng nguồn, đọc quyền và logout trả muộn, đổi phiên khi còn biểu mẫu đang nhập. |
| 10 · AI | N/A | Năm thẻ tài khoản không gọi mô hình. |
| 11 · Hiệu năng | PASS trong phạm vi | Đếm số lệnh ghi, kiểm tra trang trong thời gian giữ phản hồi để phát hiện hiển thị nhầm. Không đo tải đồng thời quy mô lớn. |
| 12 · Phục hồi | PASS | Lỗi mạng, 503, phản hồi thiếu trường, đăng nhập lại, kiểm tra quyền lại và chuyển kênh khi ghi storage thất bại. |
| 13 · Hồi quy | PASS | UI-006 đến UI-010, API 62/62, Phase 1 24/24, kiểm tra kế hoạch và truy vết Q01–Q10. |

## Kết quả chạy cuối

Chrome 159.0.8154.113 đạt 19/19 nhóm kiểm tra trong 42,164 giây từ lúc bắt đầu các ca trình duyệt. Không phát hiện lỗi JavaScript, yêu cầu ngoài nguồn thử hay trường mật khẩu trong URL. Khi chặn ghi storage, tab đăng xuất có 0 lần tự đọc hồ sơ trước Back. Tab khác nhận tín hiệu và xóa hồ sơ. Back ở tab đầu gọi lại `/me` và nhận 401. Lần kiểm tra Back về biểu mẫu chờ trường nhập sẵn sàng vì khi trình duyệt khôi phục trang cũ, sự kiện tải trang có thể không lặp lại.

Web đạt 51/51, thêm 8 ca vào bộ tự động. Build production đạt. Môi trường thử ghi nhận 10 phiên buyer và 3 phiên admin, trong đó lần lượt 7 và 1 phiên bị thu hồi. Đã tìm các dấu hiệu dữ liệu thử trong log tiến trình, không thấy chuỗi trùng. Đã dọn project và volume thử.

## Phạm vi kiểm thử và cách chạy lại

- Từ gốc kho, chạy `npm --prefix apps/web run check` và `npm --prefix apps/web run build`. Kiểm tra mới nằm ở các tệp trong [tests](../../../apps/web/tests), gồm HTML trước khi JavaScript chạy, chuẩn hóa URL, cookie, thời gian chờ và truyền tín hiệu giữa các tab.
- Dùng Python trong môi trường đã cài phụ thuộc của kho, chạy `python -B -m unittest discover -s apps/api/tests`, `python -B -m unittest discover -s IntentShop-Gemini -p test_phase1.py`, `python IntentShop-Gemini/check.py` và `python IntentShop-Gemini/check_traceability.py`.
- Lượt trình duyệt dùng Playwright ở thư mục tạm ngoài kho, Chrome headless và DB cô lập theo [check_postgres.py](../../../infra/tests/check_postgres.py). Chạy migration đến head, tạo A, B và admin thử, trỏ Uvicorn vào DB test, trỏ Next vào Uvicorn trên loopback. Làm lại các bước T02 ở trên, sau đó hạ vai trò hoặc thu hồi phiên admin trong DB thử khi đang xem hồ sơ. Lượt này chạy riêng ngoài bộ Node.
- Mô phỏng tại trình duyệt cho phản hồi đăng ký 503 và 201 sai cấu trúc, hồ sơ 200 sai cấu trúc, lỗi mạng, logout 401/503, kiểm tra quyền về muộn, ghi storage thất bại. Có cả điều hướng Back thực tế và phát sự kiện pagehide/pageshow để kiểm tra từng thời điểm. API thật trả 204 cho logout hợp lệ. Không suy rộng sang Firefox, Safari hoặc môi trường triển khai.

**Hoàn tác** · Khôi phục các thành phần tài khoản, điều hướng, CSS và thư viện web của bản `7d3c73b` trong phạm vi diff này. Nếu cần lùi bản sửa, giữ biên bản và đánh giá lại T02 trên phiên bản được dùng. Không cần lùi schema.
