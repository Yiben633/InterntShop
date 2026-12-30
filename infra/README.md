# PostgreSQL local · S02

Cấu hình này tạo một PostgreSQL cục bộ với hai database độc lập. `intentshop_dev` dành cho phát triển. `intentshop_test` dành cho kiểm thử. Cả hai dùng chung tiến trình PostgreSQL và role quản trị cục bộ. Tài khoản app riêng và quyền migration thuộc DB-002.

## Tạo lần đầu

Mở PowerShell ở thư mục gốc kho.

~~~powershell
Copy-Item infra/.env.example infra/.env
# Đặt riêng POSTGRES_PASSWORD, POSTGRES_APP_PASSWORD và POSTGRES_MIGRATION_PASSWORD.
docker compose --env-file infra/.env -f infra/compose.yaml config --quiet
docker compose --env-file infra/.env -f infra/compose.yaml up -d
docker compose --env-file infra/.env -f infra/compose.yaml ps
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/20-configure-roles.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-databases.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-roles.sh
~~~

Mẫu chỉ bind cổng `55432` trên `127.0.0.1`. Có thể đổi `POSTGRES_PORT` nếu cổng đang được dùng. `DATABASE_URL_DEV` và `DATABASE_URL_TEST` dùng role app. Hai biến `DATABASE_MIGRATION_URL_*` dùng role migration. PostgreSQL superuser chỉ dành cho bootstrap. Schema hiện chưa được tạo vì Alembic thuộc DB-003.

Nếu đổi mật khẩu có ký tự đặc biệt, percent-encode phần mật khẩu trong các URL tương ứng.

## Quyền role

Role app đăng nhập được, có quyền dùng schema và CRUD trên bảng do migration tạo. Role app không tạo schema, bảng thường hoặc bảng tạm; cũng không ALTER/DROP bảng, tạo database/role và không phải superuser. Role migration tạo cấu trúc trong schema `public` nhưng không tạo database/role. Hai role có mật khẩu riêng.

Tệp `20-configure-roles.sh` chạy trong init của volume mới. Khi volume đã tồn tại như lần DB-001, chạy lệnh cấu hình role trong nhóm lệnh đầu tiên một lần. Script có thể chạy lại mà không tạo role trùng.

## Alembic

Alembic chạy từ `IntentShop-Gemini` và chỉ dùng `DATABASE_MIGRATION_URL_DEV` hoặc `DATABASE_MIGRATION_URL_TEST` từ `infra/.env` (hoặc biến môi trường). Nếu `.venv` chưa có, tạo bằng `py -3 -m venv IntentShop-Gemini/.venv`. Sau đó cài requirements và áp migration bằng role migration:

~~~powershell
IntentShop-Gemini/.venv/Scripts/python.exe -m pip install -r IntentShop-Gemini/requirements.txt
Push-Location IntentShop-Gemini
.venv/Scripts/python.exe -m alembic -x target=dev upgrade head
.venv/Scripts/python.exe -m alembic -x target=test upgrade head
Pop-Location
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-migrations.sh
~~~

Cần Python 3.11 trở lên. Chọn rõ `target=dev` hoặc `target=test`; thiếu URL sẽ dừng với thông báo cấu hình. Revision DB-003 là mốc ban đầu, chưa tạo bảng nghiệp vụ. Các thẻ DB-006 trở đi sở hữu bảng theo từng phần. Alembic ghi `alembic_version` do role migration sở hữu; app không được đọc/sửa mốc migration.

## Kiểm tra pgvector

Chạy preflight trước mọi migration tạo chỉ mục vector:

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-vector-support.sh
~~~

Exit code 2 nghĩa là extension không có trong image, chưa bật trong database hoặc kiểu/toán tử khoảng cách `vector` chưa dùng được. Lệnh chỉ đọc catalog và thử phép tính vector; nó không cài extension, không chạy `CREATE EXTENSION` và không tạo chỉ mục. Chỉ tiếp tục lập chỉ mục khi preflight báo `PASS` cho DB đích.

## Diễn tập backup/restore

Lệnh sau tạo custom archive của DB test, khôi phục vào database tạm có tên riêng, so version cùng một probe row, rồi xóa archive, database tạm và probe khỏi nguồn:

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/backup-restore-test.sh
~~~

Nguồn luôn là `POSTGRES_DB_TEST`; script thêm một probe tạm, xác nhận bản phục hồi rồi xóa probe. Nó không reset hoặc phục hồi đè lên DB test, dev hay database tạm đã tồn tại. Đây là rehearsal cho một database; backup cluster, roles hoặc lưu archive dài hạn không thuộc DB-005.

## Làm mới database test

Lệnh này chỉ drop và tạo lại database mà `POSTGRES_DB_TEST` chỉ tới. Script từ chối chạy nếu tên test bằng tên dev. Volume PostgreSQL vẫn giữ nguyên.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/reset-test-database.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/20-configure-roles.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-databases.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-roles.sh
~~~

Dùng `docker compose down` để dừng mà giữ volume. Không thêm `-v` vào lệnh này vì nó xóa cả dữ liệu phát triển lẫn kiểm thử. Reset tạo database test mới nên phải áp lại quyền của DB-002 trước khi migration role kết nối.

## Bằng chứng và phạm vi

[DB-001](../docs/qa/S02/DB-001.md), [DB-002](../docs/qa/S02/DB-002.md), [DB-003](../docs/qa/S02/DB-003.md), [DB-004](../docs/qa/S02/DB-004.md) và [DB-005](../docs/qa/S02/DB-005.md) ghi kết quả trên PostgreSQL. Kết quả readiness ở T01 thuộc lượt kiểm thử riêng sau khi có ứng dụng.
