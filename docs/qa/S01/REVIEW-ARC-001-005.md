# Rà soát ARC-001 đến ARC-005 · S01

**Trạng thái** · DONE · Người dùng đã nghiệm thu ngày 2026-12-30. Codex kiểm tra trên Windows, Python 3.14, Chrome và Mermaid 12.4.1. Mốc trước sửa là `27841eb`.

**Kết luận** · Người dùng đã nghiệm thu bản sửa trong phạm vi thiết kế và demo cục bộ. Năm thẻ gốc vẫn DONE, tiến độ [kế hoạch chính](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#arc-001) là 20/450. NT-01 và G01 vẫn mở.

## Lỗi và kết quả chạy lại

### [ARC-001 · Ranh giới AI](../../design/ARC-001.md)

- **L1** · Phản hồi giả lập có thể tráo RAM 16 GB với VRAM 6 GB, tự thêm ngưỡng RAM từ số VRAM hoặc đảo điều kiện chuột. Bộ kiểm tra cũ chỉ tìm con số kèm đơn vị trong câu. Đã đối chiếu nhãn, các điều kiện rõ nghĩa, mục đích, phạm vi và phủ định trước khi nhận kết quả. Phản hồi sai trả về chế độ cục bộ kèm `INVALID_OR_UNGROUNDED`. Cụm từ đồng nghĩa chưa nhận biết có thể cần người mua sửa bằng tay.
- **L2** · Sơ đồ thiếu đường đọc từ tìm kiếm tới dữ liệu cửa hàng và tài liệu vẫn ghi thiếu thư viện. Đã bổ sung đường đọc, dựng được sơ đồ, kiểm tra riêng hai thao tác AI. Không gọi nhúng khi truy vấn rỗng hoặc không có ứng viên. Khi có ứng viên, chỉ gửi mô tả máy qua lọc.

### [ARC-002 · Mô hình dữ liệu](../../design/ARC-002.md)

- **L2** · Chú giải đảo chiều FK sổ kho và hai PK dùng chung chưa mang nhãn FK. Đã sửa thành `stock_movements.order_item_id → order_items.id`, đánh dấu hai cột `product_id` là PK và FK, bổ sung phiên bản tồn và dùng `bigint` cho tiền. Đã đối chiếu 21 bảng, 26 FK riêng và 27 đường nối. Quan hệ giữa sổ kho và dòng đơn được vẽ ở hai cụm.
- **L2** · Chỉ ghép theo SKU có thể lẫn hai giỏ trong T21. Tài liệu đã bổ sung chủ, giỏ, mã đơn và dòng của đúng đơn khi truy vết. Khi xóa tư vấn, bỏ liên kết tùy chọn tới đề xuất và giữ dòng giỏ theo DB-072.
- **L3** · Chuyển bốn cụm sang bố cục ngang. Với vùng trình chiếu 1.520 × 800 px, cỡ chữ nhỏ nhất ước tính từ SVG của cụm giỏ và đơn tăng từ 7,9 lên 13,3 px.

### [ARC-003 · Ý định và ngân sách](../../design/ARC-003.md)

- **L1** · “Không chấp nhận GPU rời” từng bật yêu cầu GPU rời. “Không cần GPU rời 6 GB” vẫn giữ VRAM 6 GB. “Ưu tiên RAM 16 GB” bị dùng làm ngưỡng. Đã tách bắt buộc, không bắt buộc và loại trừ. Với RAM 16 GB, tối đa 20 triệu riêng máy, loại GPU rời cho L08 và L01. Bỏ yêu cầu GPU cho thêm L02.
- **L1** · Trần “290.000đ” từng bị đọc thành 290 đồng. Đã thử lại cả dạng “290 000 đồng”, “19,5 triệu”, “19.500.000 VND” và mốc 10 tỷ. Tất cả trả đúng số nguyên VND. Giá giao dịch thực chưa có trong demo.
- **L1** · Giả lập L02 thiếu RAM hoặc VRAM từng gây lỗi so sánh với giá trị trống. Khi có ngưỡng, máy bị loại. Khi bỏ ngưỡng, thông số thiếu hiển thị “Chưa rõ”.
- **L2** · Ví dụ cũ chỉ có một câu nhưng viện dẫn lượt 3 và 5 cùng hai mục đích khác. Đã bổ sung hội thoại năm lượt, đối chiếu 5/5 trích đoạn với người mua và kiểm JSON khớp Phụ lục B.

### [ARC-004 · API](../../design/ARC-004.md)

- **L1** · API từng nhận `confirmed=1` hoặc `1.0`. Kiểm tra mới chỉ chấp nhận JSON `true`. Gửi giá trần kèm chuột mà thiếu phạm vi trả 422. Bật cả `discrete` và `exclude_discrete` cũng trả 422. Client cũ có thể bỏ `exclude_discrete` khi tìm, mặc định false.
- **L2** · Sau khi thêm chuột thủ công, biểu mẫu yêu cầu làm rõ phạm vi nếu chưa chọn. Chọn “Không giới hạn” bỏ yêu cầu nhập số tiền và phạm vi. Thay đổi GPU xóa kết quả cũ.
- **L1 ở thiết kế** · So sánh từng ghi quyền công khai và hướng dẫn xóa từng cho phép đọc lại hội thoại. Đã đối chiếu [INI-007](INI-007.md) và T27. So sánh cần phiên người mua. Sau khi nhận xóa, các truy vấn nội dung riêng trả 404 ngay cả khi đang dọn.
- **L2** · Ba phản hồi 200 từng có schema rỗng. Đã khai báo kiểu, cập nhật [OpenAPI demo](../../../IntentShop-Gemini/openapi.json) và mô tả đủ 15 trường có thể null theo từng model. Đã khớp 34 cặp phương thức và đường dẫn chính với Phụ lục A, gồm 19 thao tác ghi hoặc xử lý. Mã lỗi, cách thử lại và mẫu đơn khớp sơ đồ.

### [ARC-005 · Chiếc cuối](../../design/ARC-005.md)

- **L1** · Mermaid báo lỗi ở dòng 9 vì dấu chấm phẩy trong nhãn. Đã tách hai yêu cầu đồng thời, chỉ rõ thời điểm chờ, đọc lại tồn, commit và rollback. Dựng thành công 7/7 sơ đồ của ARC-001, ARC-002 và ARC-005.
- **L1 ở thiết kế** · Tra kết quả theo người, thao tác và khóa trước khi xét báo giá hết hạn hoặc giỏ đã đóng. Lệnh mới vẫn phải kiểm quyền, phiên bản, giá, trần, tồn sau khi chờ. Trả cùng đơn khi gửi lại đúng lệnh. Hai khóa cho cùng giỏ chỉ được tạo một đơn.
- **L2 về bằng chứng** · Mô hình cũ gây lỗi trước khi ghi. Lần này dùng hai kết nối SQLite trên tệp tạm, đồng bộ lúc bắt đầu, mỗi bên thực hiện `BEGIN IMMEDIATE`. Mô hình dùng khóa ghi của SQLite. Không suy ra hành vi khóa dòng PostgreSQL từ phép thử này.

| Phép thử trên mô hình độc lập | Kết quả |
|---|---|
| A và B, hai giỏ, L02 tồn 1, khởi tạo lại mỗi lượt | 30/30 lượt có một kết quả 201, một 409 hết hàng, tồn 0, một đơn, một dòng, một lần xuất, một sự kiện và một giỏ chuyển trạng thái. |
| Hai lệnh cùng khóa đặt bộ L02 + A01, rồi gửi lại và đổi nội dung | Cùng mã đơn khi lặp, đổi nội dung trả 409. L02 còn 0, A01 còn 3. |
| Hai khóa cho một giỏ | Một đơn được ghi, lệnh còn lại xung đột phiên bản. |
| Gây lỗi sau khi trừ A01 và ghi dòng xuất, trước khi trừ L02 | Cả 7 bảng khớp trước giao dịch. B mua được L02. A thử lại cả bộ khi L02 hết cũng không mất A01. |

## Tổng hợp 13 chiều kiểm tra

| Chiều | Kết quả | Bằng chứng và giới hạn |
|---|---|---|
| Yêu cầu | PASS | Đối chiếu đủ năm thẻ, giữ bằng chứng gốc. Sửa kết luận còn ghi chờ duyệt ở bốn biên bản đã DONE. |
| Mã nguồn | PASS | 28/28 kiểm thử ngoại tuyến, gồm 20 ca cũ và 8 ca bổ sung. |
| Dữ liệu | PASS | 12 SKU, tổng tồn 29. Khóa và quan hệ đối chiếu ở mức thiết kế. |
| Hợp đồng | PASS | OpenAPI tĩnh bằng bản do FastAPI trả về. Có 3 phản hồi 200 và 2 phản hồi 422 đúng schema. |
| Nghiệp vụ | PASS | 576 tổ hợp đối chiếu danh sách, tổng và tiền dư với CSV. Hai lựa chọn chuột × 2 phạm vi × 2 toán tử × 4 trần × 3 mức RAM × 2 mức cân nặng × 3 lựa chọn GPU. |
| Giao diện | PASS | Chrome 360 × 832 và 1280 × 832, mỗi cỡ 6 lượt tìm qua API cục bộ. Không tràn ngang, không có lỗi JavaScript trong các luồng đã thử. |
| Quyền | NOT RUN | Đã rà ma trận. Chờ API có phiên ở M03 và kiểm tra chéo chủ ở INT-050. |
| Riêng tư | PASS | Kiểm tra bằng dữ liệu tổng hợp, khóa giả và yêu cầu giả lập. Kiểm dữ liệu gửi ra thực tế tại BE-100. |
| Đồng thời | PASS mô hình | Thử SQLite độc lập như bảng trên. PostgreSQL và API đặt hàng chưa chạy, theo dõi INT-037–040. |
| AI | PASS ngoại tuyến | T06 và T07 đúng dữ liệu mẫu với bộ phân tích cục bộ. Kiểm hai adapter bằng phản hồi giả, gồm dữ kiện sai, timeout, hạn mức, từ chối và vector lỗi. Chưa gọi Gemini thật. |
| Hiệu năng | NOT RUN | Chưa đo độ trễ hay tải ứng dụng. Theo dõi QA-036–038. |
| Phục hồi | PASS mô hình | Kiểm gửi lại và lỗi giữa giao dịch. Thử trên hệ thống đơn hàng tại QA-021–025. |
| Hồi quy | PASS | L02 + A01 bằng 19.780.000 đồng, còn 220.000 đồng. Hạ trần xuống 19.700.000 đồng trả rỗng. |

**Tổng theo chiều** · 11 PASS trong phạm vi ghi ở bảng, 2 NOT RUN, 0 FAIL, 0 BLOCKED, 0 N/A. Các ca nghiệm thu ứng dụng trong `acceptance.csv` vẫn chờ triển khai.

**Chạy lại** · Tại gốc kho chạy `py -B IntentShop-Gemini/check.py` và `git diff --check`. Trong thư mục `IntentShop-Gemini`, chạy `.venv\Scripts\python.exe -B -m unittest -v test_api`. Các phép đối chiếu CSV, trình duyệt, Mermaid và SQLite được chạy riêng trong phiên rà soát.

**Hoàn tác** · So với `27841eb` và khôi phục riêng phần bị ảnh hưởng. Nếu lùi thay đổi hợp đồng demo, đồng bộ mã API, adapter, trình khởi chạy, giao diện, OpenAPI và kiểm thử trước khi chạy lại. Không có migration hoặc thay đổi dữ liệu mẫu.
