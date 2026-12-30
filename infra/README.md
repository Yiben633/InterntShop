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

## Làm mới database test

Lệnh này chỉ drop và tạo lại database mà `POSTGRES_DB_TEST` chỉ tới. Script từ chối chạy nếu tên test bằng tên dev. Volume PostgreSQL vẫn giữ nguyên.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/reset-test-database.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-databases.sh
~~~

Dùng `docker compose down` để dừng mà giữ volume. Không thêm `-v` vào lệnh này vì nó xóa cả dữ liệu phát triển lẫn kiểm thử.

## Bằng chứng và phạm vi

[DB-001](../docs/qa/S02/DB-001.md) và [DB-002](../docs/qa/S02/DB-002.md) ghi kết quả chạy trên PostgreSQL. Kết quả readiness ở T01 thuộc lượt kiểm thử riêng sau khi có ứng dụng và DB-005.
