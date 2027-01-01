# Rà soát DB-011–DB-015

**DONE** · Người dùng nghiệm thu bản sửa ngày 2027-01-01.

## Phạm vi

Rà chuỗi migration, SQLAlchemy model, seed fixture, provenance, regression test và bằng chứng DB-011 đến DB-015.

## Kết quả và sửa chữa

- Migration đi tuyến tính từ `db011_categories` đến `db015_product_provenance`; `alembic check` khớp metadata model trên DEV và TEST.
- FK category, SKU duy nhất, giá bán, cập nhật theo version và nhãn nguồn tổng hợp nhất quán. Seed hai lượt tạo 3 category và 12 SKU, không ghi đè SKU có nội dung lệch.
- Cập nhật test cấu trúc DB-015 để kiểm tra trạng thái DONE sau nghiệm thu.
- Thêm test PostgreSQL từ chối provenance trống hoặc chỉ có khoảng trắng.
- Bổ sung commit nguồn và SHA-256 `catalog.csv` vào biên bản DB-015 theo quy ước INI-011.
- Không phát hiện lỗi migration hoặc dữ liệu chưa xử lý trong phạm vi DB-011–DB-015.

## Kiểm tra

- PostgreSQL suite: **35/35 PASS**; DB-015 focused test sau bổ sung edge case: **1/1 PASS**.
- API: **63/63 PASS**; Phase 1: **30/30 PASS**; hạ tầng: **21/21 PASS**; demo ngoại tuyến: **34/34 PASS**.
- Ruff, mypy, plan, traceability và `git diff --check`: PASS.

**Kết luận** · Người dùng đã nghiệm thu sửa đổi review DB-011–DB-015 ngày 2027-01-01. Tiến độ vẫn 80/450; thẻ tiếp theo DB-016.
