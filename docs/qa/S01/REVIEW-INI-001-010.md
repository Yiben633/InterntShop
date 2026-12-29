# Rà soát INI-001 đến INI-010 · S01

Ngày 2026-12-29 · Người rà soát là Codex · Windows, PowerShell · Mốc trước chỉnh sửa `a9debf4`.

Người dùng đã nghiệm thu 10 thẻ trong hội thoại. [Kế hoạch chính](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#m01) ghi nhận 10/450 thẻ DONE, tương ứng 10/25 thẻ của M01. UX-001 đang TODO. NT-01 và G01 chưa được duyệt. Phạm vi rà soát gồm hồ sơ khảo sát, đặc tả, công cụ kiểm tra tiến độ và số liệu mẫu.

## Đối chiếu với bằng chứng gốc

| Thẻ | Commit nghiệm thu | Phát hiện và kết quả sau rà soát |
|---|---|---|
| INI-001 | `c8b506c` | Tại lúc khảo sát, Git báo thư mục chưa phải kho. Chỉ so được hai thư mục và tệp ZIP ở gốc. Không có mốc Git để khôi phục hoặc đối chiếu từng tệp trước lúc nhập kho. |
| INI-002 | `285c67f` | Kiểm kê tên tệp chưa đủ để kết luận về nội dung cá nhân. Có 17 tệp trước khi thêm `.gitignore` ở gốc. Kiểm lại bằng `git check-ignore -v --no-index` cho thấy các mẫu môi trường và bộ nhớ đệm bị loại trừ, riêng `.env.example` được giữ. |
| INI-003 | `8a0eaf9` | Kiểm lại phiên bản Git, Node, npm, Python và Docker CLI khớp biên bản. Hai bản Python 3.14 qua `py -0`. Chưa thấy 3.12. `docker version` trả mã 1 khi kết nối engine. Chưa kết luận nguyên nhân. Kiểm lại ở S02, QA-001 và QA-004. |
| INI-004 | `9f35c9e` | Tái hiện lỗi `check.py` đọc bản mẫu 0/450. Script đã ưu tiên bản chính và đối chiếu bộ đếm với số thẻ DONE. |
| INI-005 | `d02faef` | `git ls-tree -r --name-only 9f35c9e` cho 18 đường dẫn. `git diff --name-only c8b506c d02faef` chỉ có bản kế hoạch trong `Videcode/`. Đã ghi riêng thay đổi do nhập Git và các lần nghiệm thu. |
| [INI-006](INI-006.md) | `87414b9` | Bổ sung đầu ra giỏ và COD, cách so A/B theo cặp, mẫu số của chỉ số vi phạm, cách xử lý vô nghiệm và nhánh đổi trần. |
| [INI-007](INI-007.md) | `22d185a` | Khớp phụ lục A về 401, 403, 404, ranh giới tuyến vận hành, quyền chủ báo giá và quyền người quản trị. T02, T27, T29 chờ ứng dụng. |
| [INI-008](INI-008.md) | `81affba` | Tách MVP tuần 22 khỏi bản bảo vệ tuần 32. Mục tiêu nghiên cứu 30/36 không tự quyết định GO. Món A03 sẵn trong giỏ thuộc ca kiểm tổng P0. |
| [INI-009](INI-009.md) | `3215a22` | Sơ đồ cũ thêm bộ rồi mới kiểm tổng giỏ. Đã đưa kiểm tra lên trước khi ghi, bổ sung đường mua thủ công, nhánh dừng, xử lý gửi lặp trước khi kiểm giỏ đóng và hoàn tác. Cả hai sơ đồ được Mermaid 11 phân tích thành công. |
| [INI-010](INI-010.md) | `a9debf4` | 307,2 giờ là quỹ của cả 32 tuần khi hụt 20%. Đã thay cách ước lượng giữa kỳ bằng quỹ còn lại. Hết S02, S06 và S09 lần lượt còn 268,8, 192 và 134,4 giờ công việc nếu từ mốc đó có 12 giờ/tuần và dành 20% cho hồi quy, báo cáo. |

Bốn biên bản INI-006–009 còn ghi REVIEW và thiếu người duyệt trong khi kế hoạch đã ghi DONE. Đã đồng bộ theo các lần duyệt trong hội thoại. Các commit trên lưu bản gốc để tra cứu. Kết quả kiểm tra lại dưới đây thuộc lần rà soát này.

## Kiểm tra lại INI-004

Chạy `py -B IntentShop-Gemini/check.py` từ gốc kho. Kết quả khớp 450 mã duy nhất, 16 phiếu NT và 12 phiếu giai đoạn. Đối chiếu thêm trong bộ nhớ bằng `unittest.mock`, giữ nguyên tệp gốc.

| Tình huống | Kết quả quan sát | Đánh giá |
|---|---|---|
| Có cả hai kế hoạch | Chọn `Videcode/`, 10/450 DONE, thẻ đầu chưa xong UX-001 | PASS |
| Giả lập gói độc lập thiếu kế hoạch chính | Chọn bản mẫu, 0/450, INI-001 | PASS |
| Giả lập bộ đếm 9 với 10 thẻ DONE | Báo lỗi lệch bộ đếm | PASS |
| Giả lập thiếu bộ đếm | Báo lỗi thiếu bộ đếm | PASS |
| `py -B -m unittest -v test_api` trong thư mục demo | Thiếu `httpx` trong Python mặc định, lỗi khi nạp mô-đun, 0/18 ca được chạy | BLOCKED |
| Cùng bộ kiểm thử trong môi trường tạm, Python 3.14 và các gói theo `requirements.txt` | 18/18 ca đạt, thoát 0. Không gọi Gemini thật | PASS |

Để lặp lại lần chạy tạm, mở PowerShell mới trong `IntentShop-Gemini/` với `uv` và Python 3.14 có sẵn. `uv` cần tải thư viện cho môi trường tạm. Các biến bên dưới chỉ áp dụng trong cửa sổ đó.

```powershell
$env:INTENTSHOP_AI_MODE = 'local'
$env:GEMINI_API_KEY = ''
$env:PYTHON_DOTENV_DISABLED = '1'
uv run --no-config --no-cache --isolated --no-project --no-python-downloads --python 3.14 --no-build --with-requirements requirements.txt python -B -m unittest -v test_api
```

Đây là bằng chứng cho bản demo trên Python 3.14. Môi trường Python 3.12 theo README chưa được xác minh. Cả 34 ca trong `acceptance.csv` khớp phụ lục C theo mã, module, thao tác và kỳ vọng, vẫn ở trạng thái NOT RUN.

## Rà soát 13 chiều

Bảng ghi trạng thái của lần rà soát. PASS ở mức tài liệu hoặc CSV chỉ áp dụng cho nội dung mô tả trong cùng hàng.

| Chiều | Kết quả | Căn cứ và việc cần kiểm lại |
|---|---|---|
| Yêu cầu | PASS | Đã kiểm 30 ô của 10 thẻ và 13 liên kết tệp trong kế hoạch cùng hồ sơ S01. So với `a9debf4`, nội dung kế hoạch từ UX-001 trở đi giữ nguyên. |
| Mã nguồn | PASS | Chạy kiểm tra cấu trúc, chọn kế hoạch và hai ca bộ đếm sai. Kiểm tra khoảng trắng bằng `git diff --check`. Chưa có quy trình lint/kiểm kiểu của bản chính, chờ QA-002. |
| Dữ liệu | PASS | 12 SKU khớp các trường trong bảng mẫu, tổng tồn 29 tính cả hàng ẩn. Tách dữ liệu phát triển khỏi tập đánh giá M14. |
| Hợp đồng | PASS | Đối chiếu ma trận và luồng với phụ lục A. Chờ ARC-004 và kiểm hợp đồng ở QA-003. |
| Nghiệp vụ | PASS | Tính từ CSV được 4 cặp đủ thông số, cổng và tồn trước khi xét trần. Chỉ L02 + A01 nằm trong trần 20 triệu. Với mốc 19.780.000 đồng, “dưới” loại bộ, “tối đa” giữ bộ. A03 làm tổng tăng lên 20.130.000 đồng. |
| Giao diện | NOT RUN | Chỉ kiểm cú pháp sơ đồ. Kiểm giao diện thực tại QA-031–032. |
| Quyền | PASS | Thiết kế phân biệt chủ sở hữu với người quản trị. Truy cập chéo trên ứng dụng chờ INT-020, INT-035, QA-027 và INT-050. |
| Riêng tư | PASS | Biên bản dùng dữ liệu tổng hợp. Đã kiểm mẫu loại trừ theo tên. Kiểm log và xóa hội thoại thực ở QA-030, INT-049. |
| Đồng thời | NOT RUN | Chưa có giao dịch thật để thử tranh tồn và gửi lặp. Kiểm ở INT-037–040 và INT-044. |
| AI | NOT RUN | Ca ngoại tuyến dùng dữ liệu giả lập. Kiểm mô hình thật riêng ở INT-016 và INT-026, dự phòng ở INT-019 và INT-028. |
| Hiệu năng | NOT RUN | Chưa đo độ trễ hay số lần gọi mô hình. Chờ QA-036–037. |
| Phục hồi | NOT RUN | Chờ QA-021 và T33 trên bản sao thử. |
| Hồi quy | PASS | 18 ca ngoại tuyến trong môi trường tạm và đối chiếu số liệu kịch bản sinh viên. Mua COD xuyên hệ thống chờ INT-046–047. |

**Tổng theo chiều** · 8 PASS, 5 NOT RUN, 0 FAIL, 0 BLOCKED, 0 N/A. Tình trạng thiếu thư viện ở môi trường mặc định được ghi riêng trong bảng kiểm tra INI-004.

**Kết luận** · Chưa thấy lỗi chặn còn lại trong phạm vi khảo sát và thiết kế của mười thẻ. Thời gian thực tế, Docker Engine và hành vi của sản phẩm đầy đủ còn cần kiểm chứng. Nếu phải hoàn tác phần đính chính, dùng `git revert` trên riêng commit rà soát và đối chiếu lại với `a9debf4`.
