# Rà soát DB-021 đến DB-025

**Đã nghiệm thu bản sửa** · Người dùng · 2027-01-02 · M04

Đối chiếu năm thẻ đã nghiệm thu tại `e0ed617` với [ARC-002](../../design/ARC-002.md), [Phụ lục C](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#tests) và [bộ mẫu](../../../IntentShop-Gemini/catalog-snapshot.json) `catalog-small-v1`. SHA-256 của CSV sau khi chuẩn hóa CRLF thành LF là `64e245424ac3decfec42e4edd6873ab3dd132d5745ffbd2a0ed44c0de329d310`. Các ca gây lỗi chỉ dùng tệp tạm và dự án Compose riêng.

## Đối chiếu từng thẻ

| Thẻ | Quan sát trước sửa | Kết quả sau rà soát |
|---|---|---|
| [DB-021](DB-021.md) | Tên, giá, loại, cổng và thông số khớp Phụ lục C. | PASS · 8 laptop, 3 chuột, 1 bàn phím. Tồn theo nhóm lần lượt là 20, 6, 3. Giữ cân nặng L08 là NULL, VRAM là 0 và cả 12 nhãn tổng hợp. |
| [DB-022](DB-022.md) | Lỗi cân nặng ở dòng 5 báo dòng 3 khi bản ghi trước có xuống dòng và có dòng trống. CSV thiếu dấu nháy đóng, SKU dư khoảng trắng hoặc quá dài, tên chứa NUL hoặc quá dài vẫn qua bước đọc. | PASS · Báo đúng dòng bắt đầu bản ghi và lý do trước khi ghi. Đã thử cả khóa ngoại của bút toán mở sổ. Cả 4 khóa ngoại từ chối bản ghi mồ côi. |
| [DB-023](DB-023.md) | Giao dịch hoàn tác đúng khi chèn lỗi ở A04. Tuy nhiên, các bước trong lô mở lại CSV riêng nên có thể đọc các phiên bản khác nhau. | PASS · Cả giao dịch dùng một bộ giá trị đã xác minh. Lỗi P0001 ở dòng tồn cuối khiến cả 5 bảng còn 0 dòng. Bỏ lỗi thử rồi nạp lại được 3 nhóm, 12 sản phẩm, 8 thông số, 12 số dư và 10 bút toán. |
| [DB-024](DB-024.md) | Bút toán +1 và −1 có thể che một lần mở sổ sai mã, một lần mở sổ thừa hoặc lịch sử thiếu mở sổ. L05 có thể có bút toán mở sổ dù tồn ban đầu bằng 0. | PASS · Chỉ bổ sung mở sổ vào sổ trống. Kiểm tra số bút toán mở sổ theo SKU, nội dung, mã thao tác và tổng delta. Bốn tình huống sai đều bị từ chối trên DEV và TEST. Hai điều chỉnh hợp lệ bù trừ nhau vẫn được giữ. |
| [DB-025](DB-025.md) | Đổi giá L02 từ 19.490.000 lên 19.500.000 đồng và tính lại checksum trong manifest vẫn được nhận là v1. Thay tệp giữa lần tính hash và lần đọc cũng có thể đổi giá được nạp. | PASS · Trình nạp đối chiếu checksum đã chốt cho v1 và chỉ đọc một lần. Khi thay tệp trong lúc đọc, giá đã xác minh vẫn là 19.490.000 đồng. Lần nạp tiếp theo từ tệp đã đổi bị chặn. |

Ba ca DB-015, DB-017 và DB-018 dừng trước bước thử PostgreSQL vì còn so với câu báo lỗi cũ. Đã cập nhật để kiểm tra cả số dòng, SKU và lý do của từng lỗi tại L01, L08 và A01. Cả ba ca đã chạy qua phần PostgreSQL.

## Nạp đồng thời và phục hồi

Hai tiến trình chạy cùng lệnh nạp trên DEV trống và TEST đã có số dư kiểu DB-019. Cả hai hoàn tất. Nạp thêm lần nữa vẫn giữ nguyên mã bút toán, số dư và phiên bản. L02 có một bút toán +1 và tồn 1 ở phiên bản 1.

Trên từng DB thử, xóa riêng L05, L07 và dữ liệu phụ thuộc rồi đối chiếu 10 SKU còn lại. Sau khi nạp lại, cả 12 dòng khớp bản chụp trước khi xóa theo SKU, tên, loại, giá, trạng thái, thông số, cổng, số dư, phiên bản tồn, delta, loại và mã thao tác. UUID và thời điểm tạo của các dòng được tạo lại không thuộc phép so sánh này.

| Chỉ số | Trước khi xóa | Sau khi xóa | Sau phục hồi |
|---|---:|---:|---:|
| Số SKU | 12 | 10 | 12 |
| Tổng tồn | 29 | 27 | 29 |
| Số bút toán mở sổ | 10 | 9 | 10 |
| L05 | Hiện, tồn 0 | Thiếu | Hiện, tồn 0, không mở sổ |
| L07 | Ẩn, tồn 2 | Thiếu | Ẩn, tồn 2, mở sổ +2 |

## Kiểm tra 13 chiều

| Chiều | Kết quả và bằng chứng |
|---|---|
| 1. Yêu cầu | PASS · Cả năm thẻ khớp tiêu chí, phụ thuộc và biên bản. Tiến độ 90/450. |
| 2. Mã nguồn | PASS · Ruff, mypy cho API và hai lệnh nạp, kiểm tra snapshot (19 tệp), mypy demo (3 tệp), kiểm tra diff. |
| 3. Dữ liệu | PASS · 15/15 ca CSV và snapshot, gồm đơn vị, thiếu giá trị, số dòng, SKU trùng, kiểu dữ liệu manifest, LF/CRLF và checksum. |
| 4. Hợp đồng | PASS · Lệnh thành công trả đúng mã phiên bản. Dữ liệu sai định dạng báo dòng và nguyên nhân. Dữ liệu hợp lệ nhưng khác phiên bản bị chặn bằng checksum. |
| 5. Nghiệp vụ | PASS · Tồn và tổng delta đều là 29. Đủ 10 bút toán mở sổ, từng SKU khớp số dư. |
| 6. Giao diện | N/A · Năm thẻ chỉ xử lý CSV, lệnh nạp và PostgreSQL. |
| 7. Quyền | PASS · Nạp bằng tài khoản ứng dụng. Thử ghi sai khóa ngoại và kiểm tra giới hạn sửa, xóa sổ. Tài khoản migration dọn bút toán trong DB thử. |
| 8. Riêng tư | PASS · Dùng dữ liệu tổng hợp. Lỗi kết nối thử không in mật khẩu. |
| 9. Đồng thời | PASS · Hai tiến trình cùng nạp và một lần chạy lại giữ nguyên mã bút toán, số dư và phiên bản. |
| 10. AI | N/A · Các bước nạp và đối soát không gọi mô hình. |
| 11. Hiệu năng | PASS · Ghi thời gian chạy bên dưới. Kiểm tra lệnh đọc snapshot chỉ mở CSV một lần. Chưa đo tải bộ lớn thuộc M14. |
| 12. Phục hồi | PASS · Thử lỗi ở bước cuối, nạp lại, phục hồi hai SKU bị thiếu và dừng rồi khởi động lại DB thử. |
| 13. Hồi quy | PASS · PostgreSQL, pgvector, API, hạ tầng, demo, kế hoạch, truy vết và chia tập đều đạt. Đã cập nhật [hướng dẫn](../../../infra/README.md). |

## Kết quả chạy lại

| Nhóm | Kết quả |
|---|---|
| PostgreSQL 17.12 Alpine, toàn bộ bộ kiểm thử | 47/47 PASS trong 192,706 giây |
| PostgreSQL 17 với pgvector, nhóm DB-015 đến DB-025 | 13/13 PASS trong 82,078 giây |
| Hạ tầng, gồm 15 ca CSV và snapshot | 36/36 PASS |
| API và demo ngoại tuyến | 63/63 và 34/34 PASS |
| Kế hoạch và hồ sơ | 40/40 PASS |

Chạy từ gốc kho. Hai lượt PostgreSQL dùng dự án Compose với cổng và volume riêng do trình kiểm thử tự tạo và dọn.

~~~powershell
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/scripts/verify_catalog_snapshot.py
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B -m unittest -v infra.tests.test_seed_catalog
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py
$env:REVIEW_PGVECTOR = "1"
try {
    IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py -k test_db015 -k test_db016 -k test_db017 -k test_db018 -k test_db019 -k test_db02
} finally {
    Remove-Item Env:REVIEW_PGVECTOR
}
~~~

## Kết luận và hoàn tác

Bản sửa DB-021 đến DB-025 được người dùng nghiệm thu ngày 2027-01-02. Không còn lỗi chặn đã biết trong phạm vi năm thẻ. Giữ nguyên các lần nghiệm thu gốc. T03, NT-04 và G04 chờ các bước nghiệm thu riêng.

Bản sửa không đổi lược đồ hoặc CSV. Để so sánh với bản cũ, chạy mã tại `e0ed617` trong bản sao riêng. Nếu sổ hiện có mâu thuẫn, lệnh nạp từ chối và hoàn tác lô. Giữ nguyên lịch sử để đối soát từng SKU trước khi điều chỉnh.

**Nghiệm thu** · ☑ Người dùng đã nghiệm thu bản sửa DB-021–DB-025 · PASS · 2027-01-02.
