# PostgreSQL local · S02

Chạy các lệnh PowerShell từ thư mục gốc của kho. Cần Docker Compose, Python 3.11 trở lên và trình khởi chạy `py`. Dev và test dùng hai database riêng trong cùng container. Cổng mặc định là `127.0.0.1:55432`.

## Tạo và khởi động

~~~powershell
if (-not (Test-Path infra/.env)) { Copy-Item infra/.env.example infra/.env }
~~~

Mở `infra/.env` và đặt mật khẩu riêng cho admin, app và migration. Đồng bộ tên role, mật khẩu, cổng và tên DB trong cả bốn URL. Mật khẩu ở `POSTGRES_*PASSWORD` là giá trị gốc. Trong URL, mã hóa phần mật khẩu theo dạng percent-encoding. Git bỏ qua `infra/.env`.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml config --quiet
docker compose --env-file infra/.env -f infra/compose.yaml up -d --wait
docker compose --env-file infra/.env -f infra/compose.yaml ps
~~~

Volume mới tự tạo DB test và hai role. Với volume đã có role từ DB-002, áp thay đổi quyền bằng lệnh sau. Tùy chọn `--grants-only` giữ nguyên mật khẩu. Nếu cần tạo role trên volume DB-001 hoặc đồng bộ lại mật khẩu app và migration, chạy lệnh này bỏ `--grants-only`.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/20-configure-roles.sh --grants-only
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-roles.sh
~~~

DB dev ghi tên test vào `intentshop.test_database` khi khởi tạo. Volume cũ dùng cặp mặc định `intentshop_dev` và `intentshop_test` vẫn chạy được. Với volume cũ dùng tên riêng, sau khi đối chiếu tên trên server, admin khai báo một lần bằng `ALTER DATABASE "ten_dev" SET intentshop.test_database = 'ten_test'` với đúng hai tên thực tế.

## Quyền và migration

App dùng `DATABASE_URL_DEV` hoặc `DATABASE_URL_TEST`. App có CRUD trên bảng mới của migration và `USAGE` trên sequence mới. App không được tạo schema, bảng thường hay tạm, sửa cấu trúc, `TRUNCATE`, `setval` hoặc đọc và ghi `alembic_version`. Migration sở hữu bảng do mình tạo trong `public`. Cả hai role đều không có quyền quản trị. Script kiểm tra đăng nhập bằng SCRAM qua tên dịch vụ `postgres`.

Alembic đọc `DATABASE_MIGRATION_URL_DEV` và `DATABASE_MIGRATION_URL_TEST` từ `infra/.env`. Biến môi trường được ưu tiên. Chọn đúng một đích khớp tên DB và role migration. Mốc DB-003 chỉ tạo bảng phiên bản. Các thẻ từ DB-006 sẽ thêm bảng nghiệp vụ.

~~~powershell
if (-not (Test-Path IntentShop-Gemini/.venv/Scripts/python.exe)) { py -3 -m venv IntentShop-Gemini/.venv }
IntentShop-Gemini/.venv/Scripts/python.exe -m pip install -r IntentShop-Gemini/requirements.txt
IntentShop-Gemini/.venv/Scripts/python.exe -m alembic -c IntentShop-Gemini/alembic.ini -x target=dev upgrade head
IntentShop-Gemini/.venv/Scripts/python.exe -m alembic -c IntentShop-Gemini/alembic.ini -x target=test upgrade head
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-databases.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-migrations.sh db003_baseline
~~~

`verify-databases.sh` đối chiếu tên và phiên bản ở hai DB, kể cả trước migration. `verify-migrations.sh` kiểm thêm quyền, chủ sở hữu và mốc truyền vào. Khi thêm revision mới, thay `db003_baseline` bằng revision dự kiến.

## Kiểm tra pgvector

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-vector-support.sh
~~~

Chỉ tiếp tục lập chỉ mục khi mã thoát là 0. Mã 1 báo lỗi cấu hình, đăng nhập hoặc truy vấn catalog. Mã 2 báo thiếu tệp, chưa bật extension hoặc app không dùng được kiểu hay toán tử khoảng cách. Image mặc định `postgres:17.12-alpine` trả mã 2. Lệnh chỉ đọc catalog và thử khoảng cách, không cài extension hay tạo index.

## Diễn tập sao lưu và phục hồi

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/backup-restore-test.sh
~~~

Chạy trên DB test nhỏ đã migrate, lúc không có tiến trình ghi. Script chỉ đọc nguồn. Nó tạo bản sao định dạng custom, phục hồi vào DB mới trong cùng cụm và so phiên bản, tên bảng, chủ sở hữu cùng dữ liệu của các bảng `public` bằng SHA-256. Các role đã có sẵn trong cụm. Script dọn file và DB tạm khi thoát. Đây là diễn tập, không giữ bản sao dài hạn.

## Tạo lại DB test

**Bước này xóa toàn bộ dữ liệu test.** Script đối chiếu cặp DB và kiểm tra đăng nhập trước khi xóa, sau đó cấp lại quyền riêng cho test. Chạy migration cho test trước khi đối chiếu với dev. Dừng nếu lệnh nào trả lỗi.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/reset-test-database.sh
if ($LASTEXITCODE -ne 0) { throw "Reset test thất bại" }
IntentShop-Gemini/.venv/Scripts/python.exe -m alembic -c IntentShop-Gemini/alembic.ini -x target=test upgrade head
if ($LASTEXITCODE -ne 0) { throw "Migration test thất bại" }
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-databases.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-migrations.sh db003_baseline
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-roles.sh
~~~

Dừng dịch vụ và giữ volume bằng `docker compose --env-file infra/.env -f infra/compose.yaml down`.

## Kiểm thử độc lập

Sau khi cài requirements, chạy hai lượt dưới đây. Mỗi lượt tạo project Compose với tên, cổng và volume riêng, sau đó dọn môi trường vừa tạo.

~~~powershell
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py
$env:REVIEW_PGVECTOR = "1"
try {
    IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py
} finally {
    Remove-Item Env:REVIEW_PGVECTOR
}
~~~

Xem [kết quả rà soát và nghiệm thu](../docs/qa/S02/REVIEW-DB-001-005.md) cùng các biên bản gốc [DB-001](../docs/qa/S02/DB-001.md), [DB-002](../docs/qa/S02/DB-002.md), [DB-003](../docs/qa/S02/DB-003.md), [DB-004](../docs/qa/S02/DB-004.md) và [DB-005](../docs/qa/S02/DB-005.md).
