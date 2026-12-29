# Rà soát UX-001 đến UX-005 · S01

**Trạng thái** · DONE · Người dùng đã nghiệm thu ngày 2026-12-30<br>
**Ngày kiểm tra** · 2026-12-30<br>
**Mốc trước sửa** · `0a81661`

**Kết luận** · Đề nghị thông qua bản sửa ở phạm vi năm bản vẽ. Các lỗi tái hiện dưới đây đã được sửa và kiểm tra lại. Chưa thấy lỗi L0 hoặc L1 còn mở trong các luồng đã thử. Các biên bản nghiệm thu ngày 2026-12-29 vẫn là bằng chứng của phiên bản trước. NT-01 và G01 chưa được duyệt.

## Các ca tái hiện và kết quả

<a id="ux-001"></a>

### UX-001 · Duyệt danh mục

**L2 · [Trang danh mục](../../design/UX-001.html) · [Phiếu gốc](UX-001.md)**

Nhập “Chuột” ở dạng Unicode tách dấu từng trả 0 kết quả. Xóa bộ lọc làm tiêu điểm về thân trang. Đã chuẩn hóa cả tên và từ khóa, sửa tiêu điểm và màu nút lọc khi rê chuột. Đổi nội dung nhu cầu cũng ẩn phản hồi cũ.

- Bỏ qua trợ lý mở đúng vùng danh mục với 9 sản phẩm. Chọn laptop còn 6, giới hạn 20 triệu còn 5, bao gồm L03 đúng bằng trần.
- Tìm `L02`, mở chi tiết thấy 19.490.000 đ, tồn 1. Escape trả tiêu điểm về nút chi tiết. Tìm chuỗi vô nghiệm rồi xóa lọc trả 9 sản phẩm và đưa tiêu điểm vào ô tìm.
- “Chuột” dạng tách dấu và `chuot` đều trả A01, A02. `doi gio` trả L03. Ở 360 px, sắp xếp phụ kiện theo tên cho thứ tự A03, A01, A02.

<a id="ux-002"></a>

### UX-002 · Xác nhận điều kiện

**L1 · [Thẻ điều kiện](../../design/UX-002.html) · [Phiếu gốc](UX-002.md)**

Nhập RAM bằng 0, bỏ chọn chuột rồi bỏ ưu tiên nhẹ. Bản cũ vẫn xác nhận, tính 4 điều kiện cứng và nhắc cả máy lẫn chuột. Đã kiểm tra từng trường đang dùng trước khi xác nhận. Sửa giá trị sẽ ẩn xác nhận cũ. Lỗi xuất hiện cạnh trường và đưa tiêu điểm tới đó.

| Ca thử | Kết quả sau sửa |
|---|---|
| Bỏ ưu tiên nhẹ ở cấu hình ban đầu | Giữ 20.000.000 đ cho cả máy và chuột, RAM 16 GB, VRAM 6 GB. Còn 4 điều kiện cứng và 0 ưu tiên. |
| Bỏ chọn chuột và cân nặng | Còn 3 điều kiện cứng, thông báo chỉ nhắc trần laptop. |
| Trần riêng laptop 19.700.000 đ, kèm chuột, bắt buộc 1,5 kg | Giá chuột ngoài trần. Sửa RAM thành 32 GB làm mất xác nhận cũ. Bỏ cân nặng vẫn giữ RAM và trần. |
| RAM trống hoặc 0, VRAM 1.025 GB, giá 19.999.999,5 hoặc 10.000.000.001 đ | Từng giá trị bị chặn. Trần 10.000.000.000 đ và VRAM 1.024 GB cùng được chấp nhận tại đúng biên. |
| Chọn cân nặng bắt buộc | Trống, 30,1 và 1,55 kg đều bị chặn theo bước 0,1 kg của bản vẽ. 1,5 kg được xác nhận. |

**L3** · Ở 722 px, ô phạm vi cắt chữ cuối của “Cả máy + chuột”. Sau khi cho hai ô tự xếp dọc theo bề rộng thẻ, đã quan sát đủ nhãn, trần tối đa và VRAM bốn chữ số.

![UX-002 ở 360 px sau khi bỏ ưu tiên và xác nhận lại](REVIEW-UX-002-360.jpg)

<a id="ux-003"></a>

### UX-003 · So sánh

**L3 · [Bảng so sánh](../../design/UX-003.html) · [Phiếu gốc](UX-003.md)**

Nội dung cũ lộ ký hiệu kỹ thuật và nhắc số 0 ở phần giải thích. Đã thay bằng mô tả thiếu số đo và làm rõ hai mẫu minh họa độc lập với danh mục. Nút mở bảng chuyển tiêu điểm trực tiếp vào vùng cuộn.

- Cả hai thẻ và hai ô bảng đều hiện “Chưa rõ cân nặng”. Có thể thu gọn lý do của từng thẻ độc lập.
- 360 px có hai thẻ xếp dọc. Dùng mũi tên phải cuộn bảng 590 px trong khung 290 px đến `scrollLeft = 300`. Trang vẫn rộng 345 px.
- 1280 px có hai thẻ cạnh nhau. Khung và bảng cùng rộng 1.033 px. CSV thật chỉ có L08 thiếu số đo trong nhóm laptop đang bán và còn hàng.

<a id="ux-004"></a>

### UX-004 · Giỏ đề xuất

**L2 · [Giỏ đề xuất](../../design/UX-004.html) · [Phiếu gốc](UX-004.md)**

Bỏ hết hàng từng được hướng dẫn quay về UX-003 để chọn mua, trong khi hai mẫu so sánh không thể mua. Giỏ trống nay chỉ tới nút hoàn tác. Liên kết xem bảng mẫu mở đúng UX-003 ở cả hai cỡ. Phí giao mô phỏng là 0 đ theo INI-009.

Đạt 10/10 trạng thái tại mỗi cỡ 360 và 1280 px. Mở giỏ 19.780.000 đ, bỏ A01 còn 19.490.000 đ và dư 510.000 đ, xem trước, quay lại, bỏ L02 còn 0 đ và khóa xem trước. Hoàn tác hai lần khôi phục laptop rồi cả bộ. Xem trước cả bộ, bỏ L02 còn 290.000 đ và tự đóng xem trước, hoàn tác trả về 19.780.000 đ.

<a id="ux-005"></a>

### UX-005 · Tồn và đơn hàng

**L1 · [Quản trị](../../design/UX-005.html) · [Phiếu gốc](UX-005.md)**

Từ L02 tồn 1, cộng `9007199254740991` rồi cộng 1. Bản cũ ghi tăng 1 nhưng số dư vẫn là `9007199254740992`. Đã kiểm tra cả mức thay đổi và kết quả bằng `Number.isSafeInteger` cho phần dự báo và lưu. Thử lại bị chặn ngay lần cộng đầu, tồn L02 vẫn là 1. Đây là giới hạn biểu diễn của JavaScript trong bản vẽ.

- **L2** · Lý do 120 ký tự liên tiếp làm trang rộng 706 px trong vùng 345 px. Sau sửa, lưu A01 +2 ở 360 px vẫn giữ đủ 120 ký tự và trang rộng 345 px. Ở desktop, A01 +1 thành 5 và lịch sử vừa khung.
- **L2** · Lý do chỉ có khoảng trắng từng đưa người dùng về ô số lượng. Nút “Nhập lý do” nay đưa về đúng trường. Nhập 0, 0,5 hoặc làm tồn âm bị chặn. Sửa L02 từ -2 thành -1 đưa tồn về 0. Hủy bản nháp giữ nguyên số dư và lịch sử.
- **L3** · Khi có lỗi, mỗi biểu mẫu từng hiển thị hai nút đóng cùng chức năng. Đã kiểm tra chỉ còn một nút, nút thông thường hiện lại khi sửa, tiêu điểm về đúng SKU hoặc nút đổi trạng thái khi hủy.
- **L2** · Đơn nhảy bước giữ nguyên trạng thái. Thử lùi từ đã xác nhận về chờ không còn hiện thành công cũ. Chuỗi chờ → xác nhận → đang giao → đã giao cập nhật bộ đếm về 0 và khóa thao tác khi kết thúc.

![UX-005 ở 360 px khi mức giảm làm tồn dự kiến âm](REVIEW-UX-005-360.jpg)

## Phạm vi và 13 chiều kiểm tra

Trình duyệt tích hợp mở năm tệp HTML qua HTTP cục bộ. Kiểm tra tương tác chính ở 360 × 832 và 1280 × 832 CSS px. Đo bố cục ban đầu của cả năm trang ở 13 chiều rộng thực tế gồm 320, 360, 390, 391, 420, 422, 720, 722, 760, 762, 768, 1280 và 1440 px. Cả 65 tổ hợp đều có `scrollWidth = clientWidth` trên tài liệu. Các ca biên nghiệp vụ nêu trên được thử riêng.

| Chiều | Kết quả | Phạm vi |
|---|---|---|
| Yêu cầu | PASS | Đã đối chiếu cả năm tiêu chí tại [M01](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#m01). |
| Mã nguồn | PASS | Kiểm cú pháp JavaScript, ID, tham chiếu nhãn, liên kết nội bộ và khoảng trắng. |
| Dữ liệu | PASS | Giá và tồn 9 SKU công khai khớp CSV. L01 nặng 1.420 g, L08 thiếu cân nặng. |
| Hợp đồng | N/A | Bản vẽ độc lập. Kiểm API khi tích hợp. |
| Nghiệp vụ | PASS | Kiểm ngưỡng, tổng giỏ, lịch sử tồn và thứ tự đơn trên dữ liệu mẫu. |
| Giao diện | PASS | Kiểm bàn phím, trạng thái rỗng, thông báo lỗi và 65 tổ hợp bố cục. Chưa thử trình đọc màn hình. |
| Quyền | NOT RUN | Màn quản trị mô phỏng. Kiểm quyền thực tại INT-010 và INT-050. |
| Riêng tư | PASS | Dữ liệu thử tổng hợp. Không thấy lời gọi mạng hoặc ghi bộ nhớ trình duyệt trong năm tệp. |
| Đồng thời | NOT RUN | Chưa có kho dùng chung. Kiểm ở INT-037 và INT-044. |
| AI | N/A | Không gọi mô hình. |
| Hiệu năng | NOT RUN | Chờ QA-036 và QA-037. |
| Phục hồi | PASS | Xóa lọc, sửa điều kiện, hoàn tác và đóng bản nháp trong phiên thử. |
| Hồi quy | PASS | Đã chạy lại năm bản vẽ. Hành trình đầy đủ trên ứng dụng chờ INT-046 và INT-047. |

**Đối chiếu kế hoạch** · `py -B IntentShop-Gemini/check.py` từng báo đầu tệp ghi 14 trong khi đã có 15 thẻ DONE. Đã đồng bộ thành 15/450 và chạy lại đạt. ARC-001 là thẻ đầu chưa làm. 34 ca trong CSV chỉ được kiểm tra danh sách mã.

**Hoàn tác** · Đối chiếu các tệp trong bản sửa với `0a81661`. Nếu cần hoàn tác phần giao diện, khôi phục riêng bản vẽ bị ảnh hưởng và chạy lại các bước tương ứng. Giữ số thẻ DONE theo biên bản thực tế.
