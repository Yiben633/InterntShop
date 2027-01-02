# Rà soát BE-016 đến BE-020 · Quản trị sản phẩm

**REVIEW** · 2027-01-02 · Thực hiện bởi Codex · Chờ người dùng nghiệm thu bản sửa

Đối chiếu năm thẻ tại `668e15d` với [kế hoạch M04](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#be-016), [mô hình dữ liệu](../../design/ARC-002.md) và [hợp đồng API](../../design/ARC-004.md). Các lần nghiệm thu gốc vẫn được ghi nhận. Bản sửa không tăng bộ đếm 95/450.

## Lỗi tái hiện được

| Thẻ | Quan sát trước khi sửa | Kết quả sau sửa |
|---|---|---|
| [BE-016](BE-016.md) | Tạo nháp giữa hai truy vấn làm cùng một phản hồi có `total=3` nhưng chứa 4 sản phẩm. | Một câu SQL đọc tổng và trang tại cùng thời điểm. Lượt bị xen ngang trả 3/3, lượt sau trả 4/4. Trang rỗng vẫn giữ đúng tổng. |
| [BE-017](BE-017.md) | API nhận SKU `A/B`, `.` và `..` nhưng PATCH không tìm được. Đánh dấu nguồn `V3 Appendix C` là dữ liệu thật gây 500. Thông số quá lớn có thể vượt cột số nguyên. | Các ca trên trả 422 trước khi ghi. SKU có dấu, khoảng trắng bên trong và ký tự `#` vẫn dùng được khi mã hóa đúng. Hai POST hợp lệ trùng SKU chỉ tạo một nháp và một dòng thông số, không tạo tồn. |
| [BE-018](BE-018.md) | Hai tab cùng thêm thông số đầu tiên trả 200 và 500. Trường hợp có sẵn thông số vẫn trả 200 và 409. API còn nhận `expected_version=true` thay phiên bản 1. | Kiểm tra và ghi phiên bản sản phẩm trước rồi mới ghi thông số trong cùng giao dịch. Cả hai tình huống trả 200 và 409 `VERSION_CONFLICT`. PostgreSQL lưu đúng bộ thông số thắng. Phiên bản sai kiểu trả 422. |
| [BE-019](BE-019.md) | `price_vnd=true` cùng `publish=true` mở bán với giá **1 đồng**. Mở bán lại sản phẩm đang bán với giá 0 trả sai mã lỗi. | Giá phải là số nguyên JSON. Giá sai kiểu trả 422 `VALIDATION_ERROR`. Giá 0 khi yêu cầu mở bán trả 422 `PUBLISH_REQUIREMENTS_FAILED` cho cả nháp và hàng đang bán. Dữ liệu và phiên bản được giữ nguyên khi từ chối. |
| [BE-020](BE-020.md) | Số `1` được hiểu là lệnh ẩn hoặc mở bán dù hợp đồng yêu cầu boolean. | Cả hai cờ chỉ kích hoạt bằng `true`. Ẩn giữ nguyên ID, giá, thông số, số dư 7 ở phiên bản kho 3 và bút toán +7 trên PostgreSQL. SKU ẩn vẫn bị chặn tạo trùng. |

## Thử qua HTTP và PostgreSQL tạm

Chạy Uvicorn trên loopback với bộ `catalog-small-v1` trong dự án Compose riêng. Dùng phiên thử của admin và người mua. Phiên khách nhận 401, người mua nhận 403 khi đọc danh sách quản trị. Admin đọc bốn trang với `page_size=5` lần lượt nhận 5, 5, 2 và 0 dòng. Tổng luôn là 12. L07 ẩn vẫn có trong danh sách, cân nặng L08 là `null`, A01 cần USB-A.

| Thao tác trên L02 | HTTP | Trạng thái khi đọc lại | Phiên bản | Giá VND |
|---|---:|---|---:|---:|
| Ẩn ở phiên bản 1 | 200 | Ẩn | 2 | 19.490.000 |
| Sửa giá từ tab cũ ở phiên bản 1 | 409 | Ẩn | 2 | 19.490.000 |
| Mở bán với `price_vnd=true` | 422 | Ẩn | 2 | 19.490.000 |
| Mở bán lại bằng giá đã lưu | 200 | Đang bán | 3 | 19.490.000 |

Tổng tồn và tổng biến động đều là 29. Đối chiếu từng SKU, số dư, phiên bản kho, ID, delta và mã thao tác của bút toán cho kết quả giống nhau trước và sau. Dừng PostgreSQL thử khiến bước xác thực của GET trả 503 `DEPENDENCY_UNAVAILABLE`, mã tra cứu khớp header. Khi DB trở lại, GET trả 200 và L02 vẫn ở phiên bản 3.

## Kiểm tra 13 chiều

| Chiều | Kết quả |
|---|---|
| 1. Yêu cầu | PASS · Đối chiếu tiêu chí từng thẻ, giữ năm biên bản gốc và liên kết riêng bản sửa. |
| 2. Mã nguồn | PASS · Ruff cho API, demo và hạ tầng. mypy đạt trên 18 tệp API. Kiểm tra diff đạt. |
| 3. Dữ liệu | PASS · Kiểm giới hạn cột số nguyên, nguồn tổng hợp, cổng rỗng, cân nặng chưa biết và 12 SKU mẫu. |
| 4. Hợp đồng | PASS · Kiểm OpenAPI, 401/403/404/405/409/422/503, mã tra cứu và `no-store`. Cập nhật [hướng dẫn API](../../../apps/api/README.md). |
| 5. Nghiệp vụ | PASS · Tạo nháp, thay thông số, mở bán, ẩn, thử tạo trùng và mở bán lại đúng ID. Giá và sổ kho khớp. |
| 6. Giao diện | N/A · Màn hình quản trị thuộc UI-011–015. Kiểm tra danh mục công khai và chi tiết SKU ẩn chờ BE-026–027. Phản hồi 403 ở đây chỉ xác nhận quyền trên API quản trị. |
| 7. Quyền | PASS · Khách và người mua bị từ chối, kể cả khi tự gửi role admin. Ghi từ Origin khác nhận 403. |
| 8. Riêng tư | PASS · Dùng dữ liệu tổng hợp. Kiểm tra lỗi giả lập không lộ chi tiết riêng trong phản hồi hoặc log. Email thử không xuất hiện trong log quản trị. |
| 9. Đồng thời | PASS · Xen một lần tạo nháp khi phân trang, hai POST trùng SKU và hai PATCH cùng phiên bản với cả hai trạng thái có hoặc chưa có thông số. |
| 10. AI | N/A · Các thao tác quản trị không gọi mô hình. Demo chạy ngoại tuyến. |
| 11. Hiệu năng | PASS · Tổng và nội dung trang dùng một câu SQL cho danh mục. 15 ca API của nhóm chạy trong 4,262 giây. Chưa đo tải lớn. |
| 12. Phục hồi | PASS · Giả lập lỗi sau khi ghi phiên bản và trước khi ghi thông số trả 503 `DATABASE_UNAVAILABLE`. Đọc lại thấy toàn bộ bản cũ. Thử lại thành công ở phiên bản 2. Đã kiểm tra thêm ngắt và khởi động lại PostgreSQL thật. |
| 13. Hồi quy | PASS · API 78/78, PostgreSQL 17.12 Alpine 53/53, nhóm BE-016–020 với pgvector 6/6, hạ tầng 36/36, web 55/55, demo 34/34, kiểm tra hồ sơ 40/40, truy vết và chia tập đạt. |

## Cách chạy lại

Chạy từ gốc kho với môi trường Python của dự án và Docker đang hoạt động. Bộ [API](../../../apps/api/tests/test_main.py) kiểm tra đầu vào, mất kết nối giữa giao dịch và vòng đời sản phẩm. Bộ [PostgreSQL](../../../infra/tests/check_postgres.py) tạo và dọn dự án Compose riêng, đồng bộ hai giao dịch ngay trước khi ghi để kiểm tra xung đột.

~~~powershell
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s apps/api/tests -q
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py
$env:REVIEW_PGVECTOR = "1"
try {
    IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py -k test_be016 -k test_be017 -k test_be018 -k test_be019 -k test_be020
} finally {
    Remove-Item Env:REVIEW_PGVECTOR
}
~~~

## Phạm vi và hoàn tác

Bản sửa chỉ chặn đầu vào sai từ các yêu cầu mới. Không có migration hay thay đổi dữ liệu đã lưu. Nếu cần đối chiếu, dùng `668e15d` trên bản sao thử. Khi phải quay về API cũ, tạm dừng ghi danh mục vì phiên bản đó còn nhận sai kiểu giá và xử lý sai xung đột. NT-04 và G04 chưa nghiệm thu.

## Nghiệm thu bản sửa

Người dùng nghiệm thu bản sửa BE-016 đến BE-020 ngày 2027-01-02. Năm thẻ gốc vẫn DONE. Bản sửa liên thẻ được ghi nhận hoàn tất, tiến độ kế hoạch giữ 95/450.
