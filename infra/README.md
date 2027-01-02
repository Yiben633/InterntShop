# Môi trường cục bộ · S02–S03

Chạy các lệnh PowerShell từ thư mục gốc của kho. Các lệnh dưới đây đã được thử trên Windows với Python 3.12 và 3.14, Node 24, npm 11 và Docker Compose. Dừng khi có lệnh báo lỗi.

## Kiểm tra cấu trúc và phụ thuộc

~~~powershell
py -B infra/scripts/init_workspace.py
py -B IntentShop-Gemini/check.py
if (-not (Test-Path IntentShop-Gemini/.venv/Scripts/python.exe)) { py -3 -m venv IntentShop-Gemini/.venv }
IntentShop-Gemini/.venv/Scripts/python.exe -m pip install -r IntentShop-Gemini/requirements-dev.txt
npm --prefix apps/web ci --include=dev --ignore-scripts --no-audit --no-fund
npm --prefix apps/web run check
IntentShop-Gemini/.venv/Scripts/python.exe -m ruff check apps/api IntentShop-Gemini infra
IntentShop-Gemini/.venv/Scripts/python.exe -m mypy apps/api
Push-Location IntentShop-Gemini
try { .\.venv\Scripts\python.exe -m mypy app.py provider.py run_live.py } finally { Pop-Location }
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s IntentShop-Gemini -p test_phase1.py -v
IntentShop-Gemini/.venv/Scripts/python.exe -B -m unittest discover -s apps/api/tests -v
IntentShop-Gemini/.venv/Scripts/python.exe -B infra/tests/run_offline_api.py
IntentShop-Gemini/.venv/Scripts/python.exe -B -m unittest discover -s infra/tests -v
~~~

`npm run check` chạy lint, kiểm kiểu, đối chiếu client API sinh tự động và unit test web. Python dùng Ruff cho lint, mypy cho API và demo, unittest cho API và hạ tầng, cùng runner ngoại tuyến cho API demo. Các phụ thuộc Python phát triển được ghim riêng trong `requirements-dev.txt`; cài `requirements.txt` vẫn chỉ cần thiết cho runtime.

Mẫu API ở gốc kho và trong `IntentShop-Gemini/` dùng cùng bốn biến. Demo đọc `IntentShop-Gemini/.env` cạnh `provider.py`. Kiểm thử ngoại tuyến không cần khóa. Xem [hướng dẫn demo](../IntentShop-Gemini/README.md) khi cần cấu hình API.

GitHub Actions chạy [các quality gate](../.github/workflows/quality.yml) khi push, mở pull request hoặc chạy thủ công. Job web cài đúng lockfile, chạy `npm run check` để kiểm lint, kiểu, hợp đồng OpenAPI và unit test, rồi build production. Job Python chạy Ruff, mypy và toàn bộ unit test ngoại tuyến.

Để thử hai lần cài web sạch và xác nhận CI chặn schema OpenAPI đổi mà client chưa sinh lại, chạy `py -B infra/tests/check_web_lock.py`. Bài kiểm tra dùng thư mục tạm, giữ nguyên tệp schema và client trong kho.

Để đo trọn lượt cài mới từ bản sao sạch và ghi mã thoát cùng thời gian từng lệnh, chạy `py -B infra/tests/check_fresh_install.py`. Script chỉ lấy tệp đã theo dõi trong Git, bỏ `.env`, môi trường ảo, cache và `node_modules`, rồi tự dọn thư mục tạm. Không cần Docker, PostgreSQL hay khóa API.

<a id="web-demo"></a>

## Chạy giao diện với dữ liệu mẫu

Sau khi cài phụ thuộc web, tạo `infra/.env` theo hướng dẫn bên dưới và cài môi trường Python của demo, mở bốn cửa sổ PowerShell từ gốc kho. Dùng DB test cùng dữ liệu tổng hợp. Không cần khóa Gemini.

Trong cửa sổ thứ nhất, khởi động PostgreSQL.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml up -d --wait postgres
~~~

Trong cửa sổ thứ hai, khởi động API chính và chọn DB test.

~~~powershell
$env:INTENTSHOP_DB_TARGET = 'test'
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B -m uvicorn --env-file infra/.env app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000 --no-access-log
~~~

Trong cửa sổ thứ ba, khởi động API demo cục bộ.

~~~powershell
Set-Location IntentShop-Gemini
$env:PYTHON_DOTENV_DISABLED = '1'
$env:INTENTSHOP_AI_MODE = 'local'
.\.venv\Scripts\python.exe -X utf8 -B -m uvicorn app:app --host 127.0.0.1 --port 18751 --no-access-log
~~~

Trong cửa sổ thứ tư, để trống `NEXT_PUBLIC_API_BASE_URL` lúc dựng web, rồi bật chuyển tiếp đến API demo và API chính khi chạy.

~~~powershell
$env:NEXT_PUBLIC_API_BASE_URL = ''
npm --prefix apps/web run build
$env:INTENTSHOP_DEMO_PORT = '18751'
$env:INTENTSHOP_API_BASE_URL = 'http://127.0.0.1:8000'
npm --prefix apps/web run start -- --hostname 127.0.0.1 --port 3000
~~~

Mở [trang chủ](http://127.0.0.1:3000/). Trạng thái DB tự kiểm tra lại mỗi 5 giây. Để thử mất kết nối, tắt PostgreSQL trong cửa sổ thứ nhất bằng `docker compose --env-file infra/.env -f infra/compose.yaml stop postgres`. Trạng thái sẽ đổi sang chưa kết nối, còn danh mục mẫu và phân tích nhu cầu cục bộ vẫn dùng được. Khởi động lại bằng `docker compose --env-file infra/.env -f infra/compose.yaml up -d --wait postgres`. Dừng các API bằng Ctrl+C khi dùng xong.

Chỉ bật `INTENTSHOP_DEMO_PORT` và `INTENTSHOP_API_BASE_URL` cho bản thử cục bộ. Tuyến readiness chỉ gọi loopback. Chỉ HTTP 200 với `status=ok` mới báo sẵn sàng. Khi lỗi, web chỉ hiển thị mã tra cứu gồm 32 ký tự hex nếu API cung cấp, ưu tiên `X-Request-ID`. Mã đầu tiên được giữ đến khi kết nối lại. Nếu API không phản hồi, trang báo mất kết nối sau tối đa 7 giây kể từ lúc gửi yêu cầu và tự thử lại. Tuyến phân tích nhu cầu nhận hai lệnh POST JSON từ cùng nguồn HTTP. Xem [biên bản QA-001](../docs/qa/S02/QA-001.md) và [kết quả kiểm tra UI](../docs/qa/S02/REVIEW-UI-001-005.md).

## Tạo và khởi động

Dev và test dùng hai database riêng trong cùng container PostgreSQL. Cổng mặc định là `127.0.0.1:55432`.

~~~powershell
if (-not (Test-Path infra/.env)) { Copy-Item infra/.env.example infra/.env }
~~~

Mở `infra/.env` và đặt mật khẩu riêng cho admin, app và migration. Đồng bộ tên role, mật khẩu, cổng và tên DB trong cả bốn URL. Mật khẩu ở `POSTGRES_*PASSWORD` là giá trị gốc. Trong URL, mã hóa phần mật khẩu theo dạng percent-encoding. Git bỏ qua `infra/.env`.

`INTENTSHOP_SESSION_COOKIE_SECURE` nhận `auto` hoặc `always`. Mặc định `auto` bật Secure khi API thấy request HTTPS. Triển khai HTTPS sau reverse proxy/TLS termination nên đặt `always`, vì kết nối từ proxy đến API có thể dùng HTTP. Cookie phiên luôn HttpOnly. Giá trị khác bị từ chối trước khi API tạo phiên hoặc thu hồi phiên. Đặt giá trị trong biến môi trường triển khai hoặc `infra/.env`; lệnh Uvicorn ở trên nạp tệp này.

Các thao tác xác thực POST yêu cầu header `Origin` khớp origin mà API nhận. Reverse proxy phải giữ Host bên ngoài và cung cấp scheme HTTPS qua cấu hình proxy được Uvicorn tin cậy; nếu không, API có thể từ chối Origin HTTPS hợp lệ. Kiểm tra cụ thể ở [BE-012](../docs/qa/S03/BE-012.md).

Giới hạn đăng nhập sai hiện nằm trong bộ nhớ của từng tiến trình API, ngưỡng 5 lần trên cặp email/địa chỉ client trong 15 phút. Mỗi worker hoặc bản sao sẽ có bộ đếm riêng; cần bộ giới hạn chia sẻ trước khi mở rộng nhiều worker/bản sao.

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

Chạy dịch vụ `db-check` theo yêu cầu để thử kết nối từ một container riêng. Dịch vụ chờ PostgreSQL sẵn sàng rồi dùng tài khoản ứng dụng để đọc tên cả hai DB qua `postgres:5432`. Sau khi in `PASS`, container kiểm tra tự dọn.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml run --rm -T db-check
~~~

## Cổng mặc định đang bận

Khi Docker báo cổng đã được sử dụng, chọn cổng trống và sửa `POSTGRES_PORT=55433` trong `infra/.env`. Mẫu mới dùng `${POSTGRES_PORT}` ở cả bốn URL. Nếu đang dùng tệp cũ có số cổng cố định, sửa cổng trong `DATABASE_URL_DEV`, `DATABASE_URL_TEST`, `DATABASE_MIGRATION_URL_DEV` và `DATABASE_MIGRATION_URL_TEST`. Kiểm tra cả các biến đã đặt trong phiên PowerShell vì chúng có thể ghi đè tệp. Giữ cổng nội bộ `5432`.

Áp dụng cấu hình mới bằng lệnh tạo lại container. Volume dữ liệu được giữ lại. Dòng `port` phải cho thấy cổng vừa chọn trên `127.0.0.1`.

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml config --quiet
docker compose --env-file infra/.env -f infra/compose.yaml up -d --wait --force-recreate postgres
docker compose --env-file infra/.env -f infra/compose.yaml port postgres 5432
docker compose --env-file infra/.env -f infra/compose.yaml run --rm -T db-check
~~~

Khởi động lại các tiến trình trên máy dùng URL cũ. Alembic báo lỗi trước khi kết nối nếu cổng trong URL cục bộ lệch `POSTGRES_PORT`. Để hoàn tác, chọn lại cổng cũ khi cổng đã trống rồi lặp lại các lệnh trên.

## Quyền và migration

App dùng `DATABASE_URL_DEV` hoặc `DATABASE_URL_TEST`. App có CRUD trên bảng mới của migration và `USAGE` trên sequence mới. App không được tạo schema, bảng thường hay tạm, sửa cấu trúc, `TRUNCATE`, `setval` hoặc đọc và ghi `alembic_version`. Migration sở hữu bảng do mình tạo trong `public`. Cả hai role đều không có quyền quản trị. Script kiểm tra đăng nhập bằng SCRAM qua tên dịch vụ `postgres`.

Alembic đọc `DATABASE_MIGRATION_URL_DEV` và `DATABASE_MIGRATION_URL_TEST` từ `infra/.env`. API và Alembic dùng chung quy tắc ưu tiên biến môi trường khi thay `${POSTGRES_PORT}`. Nếu đặt `PYTHON_DOTENV_DISABLED=1`, cả hai chỉ dùng biến môi trường của tiến trình. Chọn đúng một đích khớp tên DB và role migration. DB-006 đến DB-009 thêm bảng `users`, `sessions`, các ràng buộc và chỉ mục. DB-010 nạp dữ liệu thử bằng lệnh riêng.

~~~powershell
if (-not (Test-Path IntentShop-Gemini/.venv/Scripts/python.exe)) { py -3 -m venv IntentShop-Gemini/.venv }
IntentShop-Gemini/.venv/Scripts/python.exe -m pip install -r IntentShop-Gemini/requirements.txt
IntentShop-Gemini/.venv/Scripts/python.exe -m alembic -c IntentShop-Gemini/alembic.ini -x target=dev upgrade head
IntentShop-Gemini/.venv/Scripts/python.exe -m alembic -c IntentShop-Gemini/alembic.ini -x target=test upgrade head
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-databases.sh
IntentShop-Gemini/.venv/Scripts/python.exe -m alembic -c IntentShop-Gemini/alembic.ini -x target=test current --check-heads
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-migrations.sh
~~~

`current --check-heads` xác nhận DB test đã lên phiên bản mới nhất trong kho. `verify-migrations.sh` kiểm tra dev và test có cùng phiên bản, đúng chủ sở hữu và quyền. Nếu cả hai DB cùng ở phiên bản cũ thì chỉ so sánh hai DB sẽ không phát hiện được.

## Đóng băng và nạp bộ dữ liệu mẫu DB-016 đến DB-025

Snapshot `catalog-small-v1` gồm 12 SKU, tổng tồn 29. L05 đang hiển thị với tồn 0, L07 ẩn với tồn 2. Lệnh sau kiểm tra dữ liệu ngoại tuyến.

~~~powershell
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/scripts/verify_catalog_snapshot.py
~~~

Trình nạp đọc CSV một lần, chuẩn hóa CRLF thành LF rồi đối chiếu SHA-256 với cả [manifest](../IntentShop-Gemini/catalog-snapshot.json) và giá trị đã chốt cho phiên bản này. Nếu dữ liệu sai định dạng, thông báo chỉ dòng bắt đầu bản ghi trong CSV và lý do. Nếu checksum lệch, khôi phục tệp từ phiên bản đã duyệt. Khi thay đổi bộ mẫu, dùng mã phiên bản mới.

Sau khi nâng DB thử lên `head`, dùng lệnh sau để nạp danh mục, thông số, cổng và số dư mẫu. Trình nạp kiểm tra dữ liệu trước khi kết nối DB và in mã snapshot sau khi giao dịch thành công.

~~~powershell
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/scripts/seed_catalog.py --target test --include-connectivity --include-inventory
~~~

Lệnh đối chiếu 8 laptop và 4 phụ kiện trong một giao dịch. Mỗi SKU có tồn ban đầu dương cần đúng một bút toán `opening` theo mã cố định. Chỉ bổ sung bút toán này khi sổ của SKU chưa có dòng nào. SKU tồn ban đầu bằng 0 không có bút toán mở sổ. Chạy lại giữ nguyên số dư, phiên bản và bút toán. Nếu phát hiện xung đột, lệnh hoàn tác cả lô. Hãy đối chiếu lịch sử trên bản sao thử trước khi xử lý chênh lệch.

Migration `0017_catalog_stock_review` kiểm tra cả dữ liệu sẵn có. Nếu dữ liệu mâu thuẫn với loại sản phẩm, GPU, cổng hoặc quy tắc ghi sổ, đối chiếu nguồn trên bản sao trước khi nâng lại. Riêng bảng `stock_movements`, tài khoản ứng dụng chỉ có quyền đọc và thêm dòng. Ghi điều chỉnh bằng `record_stock_movement` để ghi sổ và cập nhật số dư cùng nhau.

## Danh tính thử DB-010

Sau khi nâng migration đến `head`, tạo hai buyer và một admin tổng hợp trong DB dev hoặc test bằng tài khoản app:

~~~powershell
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/seed-identities.sh test
~~~

Chọn `dev` thay `test` nếu cần nạp vào DB dev. Cả hai lựa chọn đều đối chiếu cặp DB với cấu hình lúc khởi tạo trước khi ghi. Nếu báo sai cặp, kiểm tra tên DB thực tế và mục `intentshop.test_database` ở phần tạo môi trường.

Lệnh tạo hai buyer `buyer-a@intentshop.invalid`, `buyer-b@intentshop.invalid` và admin `admin@intentshop.invalid` trên môi trường thử. Chạy lại giữ nguyên ID, vai trò và phiên. Nếu email trùng sau khi đổi sang chữ thường và vai trò khác, giao dịch hoàn tác toàn bộ. Ba danh tính chưa có mật khẩu để đăng nhập.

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
IntentShop-Gemini/.venv/Scripts/python.exe -m alembic -c IntentShop-Gemini/alembic.ini -x target=test current --check-heads
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-migrations.sh
docker compose --env-file infra/.env -f infra/compose.yaml exec -T postgres bash /opt/intentshop-scripts/verify-roles.sh
~~~

Dừng dịch vụ và giữ volume bằng `docker compose --env-file infra/.env -f infra/compose.yaml down`.

## Kiểm thử độc lập

Sau khi cài requirements, chạy kiểm tra API ngoại tuyến rồi thử hai cấu hình PostgreSQL. Mỗi lượt DB tạo project Compose với tên, cổng và volume riêng, thử đổi cổng khi bị chiếm rồi dọn môi trường vừa tạo. Có thể chạy riêng T01 bằng `IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py DatabaseReview.test_t01_stop_and_restart_same_database`. Ca này giữ nguyên cổng khi dừng và khởi động lại PostgreSQL thử, kiểm tra live, ready và mã tra cứu.

~~~powershell
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/run_offline_api.py
IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py
$env:REVIEW_PGVECTOR = "1"
try {
    IntentShop-Gemini/.venv/Scripts/python.exe -X utf8 -B infra/tests/check_postgres.py
} finally {
    Remove-Item Env:REVIEW_PGVECTOR
}
~~~

Xem [kết quả rà soát và nghiệm thu](../docs/qa/S02/REVIEW-DB-001-005.md) cùng các biên bản gốc [DB-001](../docs/qa/S02/DB-001.md), [DB-002](../docs/qa/S02/DB-002.md), [DB-003](../docs/qa/S02/DB-003.md), [DB-004](../docs/qa/S02/DB-004.md) và [DB-005](../docs/qa/S02/DB-005.md).
