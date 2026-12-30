# PostgreSQL local · S02

Cấu hình này tạo một PostgreSQL cục bộ với hai database độc lập. `intentshop_dev` dành cho phát triển. `intentshop_test` dành cho kiểm thử. Cả hai dùng chung tiến trình PostgreSQL và role quản trị cục bộ. Tài khoản app riêng và quyền migration thuộc DB-002.

## Tạo lần đầu

Mở PowerShell ở thư mục gốc kho.

~~~powershell
Copy-Item infra/.env.example infra/.env
# Mở infra/.env và thay POSTGRES_PASSWORD nếu cần.
docker compose --env-file infra/.env -f infra/compose.yaml config --quiet
docker compose --env-file infra/.env -f infra/compose.yaml up -d
docker compose --env-file infra/.env -f infra/compose.yaml ps
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-databases.sh
~~~

Mẫu chỉ bind cổng `55432` trên `127.0.0.1`. Có thể đổi `POSTGRES_PORT` nếu cổng đang được dùng. Hai URL host-side riêng nằm trong `infra/.env`. Ứng dụng có thể chọn `DATABASE_URL_DEV` hoặc `DATABASE_URL_TEST` ở các thẻ cấu hình sau. Schema hiện chưa được tạo vì Alembic thuộc DB-003.

Nếu đổi mật khẩu có ký tự đặc biệt, percent-encode phần mật khẩu trong hai URL.

## Làm mới database test

Lệnh này chỉ drop và tạo lại database mà `POSTGRES_DB_TEST` chỉ tới. Script từ chối chạy nếu tên test bằng tên dev. Volume PostgreSQL vẫn giữ nguyên.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/reset-test-database.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-databases.sh
~~~

Dùng `docker compose down` để dừng mà giữ volume. Không thêm `-v` vào lệnh này vì nó xóa cả dữ liệu phát triển lẫn kiểm thử.

## Bằng chứng và phạm vi

[DB-001](../docs/qa/S02/DB-001.md) ghi rõ các kiểm tra tĩnh và trạng thái chạy PostgreSQL trên máy. Kết quả readiness ở T01 thuộc lượt kiểm thử riêng sau khi có ứng dụng và DB-005.
