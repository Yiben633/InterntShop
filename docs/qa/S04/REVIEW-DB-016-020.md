# Rà soát DB-016 đến DB-020

**Đã nghiệm thu bản sửa** · Người dùng · 2027-01-02 · M04

Người dùng nghiệm thu bản sửa rà soát DB-016 đến DB-020 ngày 2027-01-02. Các thẻ DB-016 đến DB-020 đã nghiệm thu trước đó; bản sửa được ghi nhận là rà soát liên thẻ, không tăng bộ đếm tiến độ.

Đối chiếu 5 thẻ đã nghiệm thu tại commit `9587b8a` với ARC-002, Phụ lục C và dữ liệu tổng hợp `IntentShop-Gemini/catalog.csv`. SHA-256 của CSV là `64e245424ac3decfec42e4edd6873ab3dd132d5745ffbd2a0ed44c0de329d310`.

## Lỗi đã tái hiện và kết quả sau sửa

| Thẻ | Trước khi sửa | Sau khi sửa trên PostgreSQL DEV và TEST |
|---|---|---|
| [DB-016](DB-016.md) | PK và FK đúng nhưng có thể gắn thông số laptop vào chuột A01. | Chặn cả ghi sai loại và đổi loại sản phẩm hoặc đổi mã danh mục khiến thông số sai. PK vẫn chặn dòng thứ hai và FK chặn UUID không tồn tại. |
| [DB-017](DB-017.md) | L02 dùng GPU rời vẫn nhận VRAM 0. | Trình nạp và DB từ chối cặp GPU và VRAM mâu thuẫn. Dữ liệu thiếu vẫn là NULL. L08 có cân nặng NULL và VRAM 0. |
| [DB-018](DB-018.md) | DB chỉ kiểm tra dạng mảng nên nhận cả USB-D và phần tử null. ORM ghi `None` thành JSON null và bị từ chối. | Chỉ nhận USB-A và USB-C, không lặp. Đảo thứ tự hai cổng vẫn tương đương. ORM ghi SQL NULL. Khi nạp cổng cho phụ kiện, phiên bản sản phẩm tăng đúng một lần. Tên A01 đổi vẫn dùng cổng ghi trong nguồn. |
| [DB-019](DB-019.md) | SQL trực tiếp đổi tồn L02 từ 1 lên 2 nhưng phiên bản vẫn là 1. Một phiên cũ có thể ghi đè. | Phiên bản tăng lên 2. Thử xen kẽ SQL và ORM cho thấy phiên cũ bị từ chối. Không ghi được tồn âm hoặc hạ phiên bản. |
| [DB-020](DB-020.md) | Khi thiếu dòng tồn, bắt lỗi rồi commit vẫn để lại một bút toán. Lý do chỉ chứa tab được chấp nhận. Quyền sửa và xóa có thể làm mất mã chống lặp. | Dùng savepoint nên còn 0 bút toán sau lỗi. Có thể dùng lại mã khi đã có dòng tồn. Chặn nội dung trắng, mã có khoảng trắng ở hai đầu và lượng điều chỉnh không nguyên. Tài khoản ứng dụng chỉ được đọc và thêm dòng sổ. |

## Chạy liên thẻ

- Lần đầu chạy lệnh nạp thật, psycopg từ chối URL theo cú pháp SQLAlchemy. Đã chuyển sang URL PostgreSQL trước khi kết nối. Thử cấu hình kết nối sai cho thấy lệnh trả lỗi và không in mật khẩu thử.
- Cố ý đặt A04 lệch tồn ở cuối lô. Toàn bộ thông số, cổng, phiên bản và số dư sau lỗi trùng bản chụp trước khi chạy. Chạy lại hai lần với dữ liệu đúng giữ nguyên 12 SKU, 8 laptop, 4 phụ kiện và tổng tồn 29. Các hàm nạp riêng cũng từ chối SKU đã đổi nguồn.
- Hai phiên cùng gửi mã tăng L02 thêm 2. Từ tồn 1 và phiên bản 1, kết quả là tồn 3, phiên bản 2 và một bút toán. Gửi lại cùng nội dung trả cùng ID. Đổi riêng từng trường sản phẩm, lượng, loại, lý do hoặc dòng đơn đều bị từ chối.
- Hai phiên khác mã cùng rút 3 món còn lại. Chỉ một lần rút thành công. L02 còn 0, phiên bản 3, có hai bút toán với tổng biến động −1. Tồn ban đầu 1 cộng tổng biến động −1 khớp số dư 0. Gửi lại mã thắng giữ nguyên số dư. L05 hết hàng vẫn có số dư 0 và phiên bản 1 sau lệnh giảm lỗi.
- Kiểm tra trạng thái nghiệm thu của từng thẻ bằng kế hoạch trong `Videcode`. Bản đi kèm trong `IntentShop-Gemini` là mẫu khởi đầu.

## Kết quả kiểm thử

| Nhóm | Kết quả |
|---|---|
| PostgreSQL 17.12 Alpine, toàn bộ `infra/tests/check_postgres.py` | 41/41 đạt trong 177,228 giây, gồm 6 ca của nhóm DB-016 đến DB-020 |
| PostgreSQL 17 với pgvector, chỉ nhóm DB-016 đến DB-020 | 6/6 đạt trong 47,521 giây |
| Kế hoạch và hồ sơ nghiệm thu | 36/36 đạt |
| API, demo ngoại tuyến và hạ tầng | Lần lượt 63/63, 34/34 và 24/24 đạt |
| Kiểm tra bổ sung | Ruff, mypy API và trình nạp (18 tệp), mypy demo (3 tệp), kế hoạch, truy vết, tự kiểm tra chia tập và `git diff --check` đều đạt |

Chạy lại nhóm kiểm thử từ gốc kho khi Docker hoạt động.

~~~powershell
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py -k test_db016 -k test_db017 -k test_db018 -k test_db019 -k test_db020
~~~

## Nâng cấp và hoàn tác

Migration [0017_catalog_stock_review.py](../../../IntentShop-Gemini/migrations/versions/0017_catalog_stock_review.py) nối tiếp `db020_stock_movements`. Trên bản sao thử đã có dữ liệu, hạ về DB-020 rồi nâng lại giữ nguyên ảnh chụp 12 SKU. Thử chèn thông số sai loại ở bản cũ làm quá trình nâng cấp dừng và hoàn tác. Sau khi bỏ dòng sai trong bản thử, nâng lại thành công và `alembic check` không phát hiện chênh lệch.

Nếu gặp dữ liệu cũ không hợp lệ, đối chiếu nguồn trước khi nâng lại. Để thử hoàn tác trên bản sao, dùng Alembic `downgrade db020_stock_movements` cùng mã ứng dụng ở commit gốc. Thao tác này bỏ các ràng buộc mới và khôi phục quyền sửa, xóa sổ của phiên bản cũ.

## Phạm vi kiểm chứng

Các lượt chạy dùng dự án Compose riêng, tách khỏi dữ liệu đang sử dụng. Số dư ban đầu do DB-019 nạp. Bút toán mở sổ thuộc DB-024 và đối soát số dư từ toàn bộ lịch sử thuộc INT-009. T03, T21 và T25 chưa nghiệm thu qua lượt rà soát này. FK dòng đơn chờ M11 theo Phụ lục A.
