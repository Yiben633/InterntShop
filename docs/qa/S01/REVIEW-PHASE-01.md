# Rà soát Phase 1 · Yêu cầu và thiết kế

**DONE** · 2026-12-30 · Người rà soát · Codex · [M01, S01](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#m01) · Mốc trước sửa `f75802d`

- [x] Người dùng đã nghiệm thu bản sửa Phase 1 ngày 2026-12-30 trong phạm vi thiết kế và demo cục bộ.
- [x] Người dùng đã nghiệm thu lại NT-01 và xác nhận GO ngày 2026-12-30 cho bản sửa `7d19e09`.
- [x] Người dùng đã nghiệm thu lại G01 và xác nhận GO ngày 2026-12-30 sau quyết định NT-01 tại `b1f3d37`.

Đã đối chiếu 25/25 thẻ và 13 chiều. Không còn lỗi L0/L1 đã biết trong phần đã thử. Cả 46 kiểm thử ngoại tuyến đạt. [Sổ nghiệm thu sản phẩm](../../../IntentShop-Gemini/acceptance.csv) vẫn ghi 34/34 ca NOT RUN.

Theo Phụ lục D, [NT-01](NT-01.md) và [G01](G01.md) đã được mở lại và duyệt GO cho bản sửa. Quyết định GO tại `5ba72cc` và `f75802d` thuộc bản gốc. Giữ 25 thẻ DONE, không cộng phiếu vào tiến độ 25/450. DB-001 đủ điều kiện bắt đầu.

## Lỗi tái hiện và kết quả sau sửa

| Mức | Cách tái hiện và tác động | Đã sửa và kiểm tra lại |
|---|---|---|
| L1 | “Chạy trên máy, cần GPU rời có ít nhất 6 GB VRAM.” cho GPU rời nhưng mất ngưỡng VRAM. Mô hình giả lập cũng có thể bỏ ngưỡng này hoặc dùng 16 GB RAM làm VRAM trong “RAM 16 GB GPU rời”. | Nhận ngưỡng theo linh kiện, chặn bỏ hoặc mượn dung lượng ở cả hai chiều. Thử có và không có dấu phẩy, chấp nhận “16 GB RAM” có nguồn. Phản hồi sai trả cảnh báo và dùng phân tích cục bộ. |
| L1 | “Ưu tiên máy nặng tối đa 1,5 kg” bị coi là ngưỡng bắt buộc, có thể loại sai máy. “Cả máy và phụ kiện” chưa xác định được phạm vi. | Tách ưu tiên và phủ định khỏi giới hạn cứng, giữ RAM đứng cạnh. Phạm vi cả bộ là `basket`. Câu mở đầu giữ đủ “chơi game nhẹ” và giá ước lượng. |
| L2 | Trích đoạn JSON tại Phụ lục B không nguyên văn lời thoại. RAM xuất hiện ở lượt khác trong INI-015. INI-009 gắn INT-036 vào bước dừng ở báo giá. | Đối chiếu từng chữ cả 5 lượt, nguồn RAM ở lượt 3 và VRAM ở lượt 5. Tách T20 xem trước, INT-036 đặt thành công, T22/INT-038 gửi lại. T07 dùng trần 19,5 triệu riêng. |
| L2 | Bỏ T29 khỏi Q01, gán PASS khi chưa chạy hoặc để đường dẫn bằng chứng rỗng vẫn có thể lọt kiểm tra. Bản Markdown và CSV ghi bằng chứng khác nhau. | So Q và T với Phụ lục A/C, kiểm tra trạng thái thực, lý do, kết quả và đường dẫn. Thử dữ liệu sai trên bản sao trong bộ nhớ. Đồng bộ INI-011 đến INI-014, không sửa sổ chạy thật. |
| L2 | Dòng CSV thiếu ô có thể gây lỗi khi đọc. Seed rỗng bỏ qua đối chiếu. Dùng cùng đường dẫn khi chia tập có thể ghi đè đầu vào. | Chặn thiếu/thừa cột, tiêu đề lặp, seed trống và ghi lên tệp nguồn. Thử trong thư mục tạm, xác nhận đầu vào nguyên vẹn và không in nội dung câu trùng. |
| L2 | Ở 360 px, bấm liên tiếp “Bỏ qua trợ lý” rồi “Laptop” khi trang cuộn. 1/12 lần trúng vùng bao quanh nút, vẫn còn 9 sản phẩm. Đợi cuộn xong đạt 12/12. | [UX-001](../../design/UX-001.html) nhảy thẳng tới danh mục. Bấm lại ngay 30/30 lượt đều còn 6 laptop. |
| L2 | Kế hoạch còn nói G01 đang chờ ở đoạn ghi quyết định cũ. Công cụ chưa phân biệt trạng thái phiếu với chữ GO trong dòng phụ thuộc, chưa kiểm danh sách đã tích. | Tách lần duyệt cũ và trạng thái hiện hành. Kiểm cả mã, thứ tự phiếu, mục đạt và hồi quy. Thử bỏ dấu tích, xóa dòng hồi quy và đưa GO cũ vào phiếu REVIEW. |
| L3 | INI-012 mô tả bỏ dấu, mẫu số RRF và đơn vị chia tập chưa rõ. | Khớp chuẩn hóa của demo, công thức chia cho `n/61` ở Phụ lục B và 24/36 họ độc lập ở INI-013. |

## Đối chiếu từng thẻ

Các kết quả dưới đây là kiểm tra lại ngày 2026-12-30. Số liệu trong [đợt INI](REVIEW-INI-001-010.md), [đợt UX](REVIEW-UX-001-005.md) và [đợt ARC](REVIEW-ARC-001-005.md) là bằng chứng tại từng mốc cũ.

| Thẻ | Căn cứ đã kiểm tra |
|---|---|
| INI-001 | Đối chiếu biên bản khảo sát trước khi có Git với lịch sử nhập kho. Trước lần sửa này, main sạch tại `f75802d`. |
| INI-002 | Kiểm mẫu bỏ qua tệp môi trường, thư mục ảo và cache. Git vẫn theo dõi `.env.example`. Phạm vi kiểm kê tên không bao gồm nội dung ZIP. |
| INI-003 | Kiểm kê công cụ Windows. Chạy trên Python 3.14.5. Chưa thấy 3.12. Docker CLI có mặt, kết nối engine bị chặn. |
| INI-004 | Checker dùng đúng bản chính 25/450. Bản mẫu độc lập vẫn 0/450. Môi trường ảo nạp được httpx, `pip check` đạt. |
| INI-005 | 18 đường dẫn tại `9f35c9e`. So `c8b506c` với `d02faef` chỉ thay kế hoạch chính. |
| [INI-006](INI-006.md) | Câu mở đầu có ba mục đích, 20 triệu là mốc ước lượng. Chưa gán RAM hoặc GPU. Mục tiêu nghiên cứu chờ M14. |
| [INI-007](INI-007.md) | Đối chiếu khách, A/B, admin, quyền sở hữu và lỗi 401/403/404 với ARC-004. Chờ quyền thật T02/T29. |
| [INI-008](INI-008.md) | Phạm vi P0 bao phủ Q01–Q10, gồm quyền, giao dịch, dự phòng và đánh giá. P1/P2 không thay điều kiện bắt buộc. |
| [INI-009](INI-009.md) | Dựng 2 sơ đồ. Truy lại các điểm xác nhận, dừng, giỏ có A03, xem trước và các nhánh đặt lại. |
| [INI-010](INI-010.md) | 15 giờ × 32 tuần = 480 giờ giả định. Trừ 96 giờ dự phòng còn 384 giờ. Giữ rủi ro môi trường R03 cho S02. |
| [UX-001](UX-001.md) | 9 sản phẩm công khai → 6 laptop → 5 máy tối đa 20 triệu. Giá L02 đúng. Đóng bằng Escape, xóa lọc, tìm “Chuột” dạng NFD được 2 mẫu. |
| [UX-002](UX-002.md) | Bỏ ưu tiên cân nặng vẫn giữ trần, RAM và VRAM. RAM 0 bị chặn, focus về trường sai. Bỏ chuột chuyển sang riêng laptop. |
| [UX-003](UX-003.md) | Hai thẻ xếp dọc ở 360 px, ngang ở 1280 px. Hai thẻ và hai ô bảng đều ghi “Chưa rõ cân nặng”. Bảng cuộn riêng 286 px ở 360 px, 0 ở 1280 px. |
| [UX-004](UX-004.md) | Bỏ chuột giảm từ 19.780.000 xuống 19.490.000 đồng. Xóa máy làm mất báo giá, khóa nút xem trước. Hoàn tác hai lần khôi phục tổng. |
| [UX-005](UX-005.md) | Chặn tồn âm và giá trị vượt miền số an toàn. Tồn 1 về 0 với lý do 120 ký tự. Chặn nhảy bước, đi đúng thứ tự đến đã giao. |
| [ARC-001](../../design/ARC-001.md) | Dựng sơ đồ, so biên web, API, DB và mô hình. Demo chỉ gửi ứng viên hợp lệ để nhúng trong kiểm thử giả lập. |
| [ARC-002](../../design/ARC-002.md) | 5 sơ đồ, 21 bảng, 26 FK. 27 đường nối vì quan hệ dòng đơn và biến động kho xuất hiện ở 2 cụm. |
| [ARC-003](../../design/ARC-003.md) | So JSON với Phụ lục B, từng lượt và đoạn trích với kịch bản chuẩn và INI-015. Demo nhận từng lần nhập riêng. |
| [ARC-004](../../design/ARC-004.md) | Đối chiếu tập method và đường dẫn với Phụ lục A. OpenAPI tĩnh khớp FastAPI. Kiểm phản hồi thành công, 422, xác nhận và dự phòng. |
| [ARC-005](../../design/ARC-005.md) | Dựng sơ đồ tranh tồn. Kiểm mô hình giao dịch tạm, giới hạn nêu bên dưới. |
| [INI-011](INI-011.md) | 12/12 SKU tổng hợp khớp bảng Phụ lục C, tồn 29. SHA-256 catalog khớp mốc đã ghi. |
| [INI-012](INI-012.md) | Từ khóa bỏ dấu và loại trùng, hòa theo SKU. Kiểm ứng viên giữa chế độ lọc và xếp hạng, kể cả truy vấn không khớp. |
| [INI-013](INI-013.md) | Chạy assign/check với 60 họ, 120 câu giả lập. 6 nhóm đều chia 4/6. Phát hiện đổi tập sau seed và trùng câu qua tập. |
| [INI-014](INI-014.md) | 10 yêu cầu khớp bốn bảng INI-011–014, [CSV](INI-014-traceability.csv) và kế hoạch. T01 là ca nền riêng. T29 và T33 được truy vết ở nhiều yêu cầu. |
| [INI-015](INI-015.md) | Diễn tập A0–A9, RAM ≥64 GB vô nghiệm, hạ trần còn 19,7 triệu thiếu 80.000 đồng. Có sẵn A03 thì tổng dự kiến 20.130.000 đồng. |

## Kết quả 13 chiều theo Phụ lục D

| Chiều | Kết quả và giới hạn |
|---|---|
| 1 · Yêu cầu | PASS trong M01. 25 thẻ theo đúng thứ tự, 77 mục đã tích. Trạng thái hai phiếu khớp kế hoạch. |
| 2 · Mã nguồn | PASS kiểm tra cú pháp, thụt dòng, phụ thuộc và 46 kiểm thử. NOT RUN kiểm kiểu và lint chuyên dụng do môi trường chưa có công cụ. |
| 3 · Dữ liệu | PASS với catalog và CSV thử. T01/T03 NOT RUN trên DB. Docker Engine chưa kết nối được, cần kiểm tra lại ở M02. |
| 4 · Hợp đồng | PASS hợp đồng thiết kế và 3 API demo. API tài khoản, hội thoại lưu phiên, giỏ và đơn NOT RUN. |
| 5 · Nghiệp vụ | PASS 576 tổ hợp bộ lọc. Số ca trả 0/1/2/3 kết quả lần lượt là 243/117/123/93. L02 + A01 giá 19.780.000 đồng, dư 220.000. Trần bằng tổng thì `lte` đạt, `lt` rỗng. |
| 6 · Giao diện | PASS 65 bố cục, tương tác trên 5 bản vẽ và demo ở 360/1280 px. Không tràn ngang trang, không lỗi JavaScript. UAT sản phẩm NOT RUN. |
| 7 · Quyền | PASS đặc tả. NOT RUN với tài khoản thật, đổi A/B, tài nguyên khác chủ hoặc API quản trị. |
| 8 · Riêng tư | PASS trong thử nghiệm ngoại tuyến. Dữ liệu tổng hợp, không gọi dịch vụ ngoài. Kiểm URL, header giả và lỗi chia tập. Log sản phẩm và xóa phiên T27 NOT RUN. |
| 9 · Đồng thời | PASS 5 đợt × 16 truy vấn ASGI với hai trần xen kẽ, 0 sai kết quả. Mô hình SQLite tranh L02 đạt 30/30. PostgreSQL và API đặt hàng NOT RUN. |
| 10 · AI | PASS quy tắc cục bộ và phản hồi giả lập sai schema, thiếu nguồn, timeout, hạn mức và lỗi vector. Gemini thật, chi phí và bộ đo M14 NOT RUN. |
| 11 · Hiệu năng | PASS đo tham khảo trong tiến trình. 10 lượt làm nóng, 100 lượt tuần tự, p50 2,42 ms và p95 3,09 ms, 0 lỗi. Đỉnh cấp phát Python ghi nhận trong đợt đồng thời 672 KiB. Chưa đo tải sản phẩm. |
| 12 · Phục hồi | PASS dự phòng cục bộ, hoàn tác và mở lại bản sao SQLite thử. Khôi phục PostgreSQL T33 NOT RUN. |
| 13 · Hồi quy | PASS checker kế hoạch, truy vết, chia tập, bộ API và hồ sơ, dựng 9 sơ đồ. Các ca sản phẩm phải chạy riêng theo module trong sổ. |

## Cách kiểm tra lại

Chạy từ `IntentShop-Gemini` trên Windows với môi trường ảo đã cài phụ thuộc. [Kiểm thử API](../../../IntentShop-Gemini/test_api.py) có 34 phương thức, gồm một phương thức chạy 576 tổ hợp. [Kiểm thử hồ sơ](../../../IntentShop-Gemini/test_phase1.py) có 12 phương thức. Không cộng số tổ hợp vào tổng 46.

~~~powershell
.\.venv\Scripts\python.exe -B -m pip check
.\.venv\Scripts\python.exe -X utf8 -B check.py
.\.venv\Scripts\python.exe -X utf8 -B check_traceability.py
.\.venv\Scripts\python.exe -X utf8 -B check_split.py self-test
.\.venv\Scripts\python.exe -X utf8 -B -m unittest -q test_api test_phase1
~~~

Các phép thử bổ sung trong phiên rà soát này được chạy riêng.

- **Trình duyệt** · Chrome 159.0.8154.113 headless. Kiểm các chiều rộng 320, 360, 390, 391, 420, 422, 720, 722, 760, 762, 768, 1280 và 1440 px, cao 832 px. So chiều rộng tài liệu với viewport, ID trùng, đích của nhãn và thuộc tính ARIA. Dựng từng khối Mermaid thành SVG. Mở FastAPI trên loopback ở chế độ local, kiểm giá ước lượng, sửa biểu mẫu, xóa kết quả cũ, trần 20 triệu, 19,7 triệu và hai toán tử tại 19.780.000 đồng.
- **Đối chiếu giá** · Tính riêng từ CSV, lọc hàng đang bán còn tồn, ghép chuột rẻ nhất đúng cổng. So SKU, chuột, tổng, phần dư và thứ tự tối đa ba kết quả. Thử 2 lựa chọn chuột × 2 phạm vi × 2 toán tử × 4 trần × 3 ngưỡng RAM × 2 ngưỡng cân nặng × 3 chính sách GPU.
- **Đo cục bộ** · Gửi yêu cầu gợi ý bằng ASGITransport, luân phiên trần 19,7 và 20 triệu cho bộ chuẩn. Không qua mạng hoặc gọi mô hình. Đo cấp phát riêng bằng tracemalloc. Thời gian phụ thuộc máy và chỉ phản ánh lần đo này.
- **Giao dịch tham chiếu** · Trong thư mục tạm, hai kết nối SQLite đồng bộ lúc bắt đầu. Mỗi lần tranh chiếc cuối chỉ có một đơn và một lần trừ tồn. Với bộ hai dòng, tạo lỗi sau dòng đầu thì kho về 1/4 và không còn bản ghi dở. Gửi lại cùng khóa và nội dung trả đơn cũ. Đổi nội dung hoặc dùng khóa thứ hai cho giỏ đã chuyển thành đơn không ghi thêm. Bản sao mở lại có một đơn, hai dòng, hai biến động và tồn 0/3. SQLite tuần tự hóa ghi, chưa kiểm chứng khóa hàng của PostgreSQL. Chạy lại qua INT-037–040, QA-021–025 và T33 khi có hệ thống.

**Hoàn tác** · Đối chiếu với `f75802d`, hoàn nguyên riêng phần sửa liên quan cùng kiểm thử và tài liệu đi kèm, rồi chạy lại các lệnh trên. Không có migration, thay đổi catalog, khóa thật hay cập nhật kết quả T01–T34 trong đợt này.
