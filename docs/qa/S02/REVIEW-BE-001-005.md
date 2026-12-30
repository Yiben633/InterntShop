# Rà soát BE-001 đến BE-005

**DONE** · 2026-12-30 · Người thực hiện · Codex · Người dùng đã nghiệm thu bản sửa · Mốc trước sửa `3cccbd9`

Đã đối chiếu năm thẻ với [kế hoạch](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#be-001), [ARC-004](../../design/ARC-004.md) và [hướng dẫn API](../../../apps/api/README.md). Giữ nguyên kết quả nghiệm thu gốc và 40/450 thẻ DONE. NT-02 và G02 chưa có quyết định GO.

## Phát hiện, cách tái hiện và kết quả sửa

| Thẻ | Mức | Trước khi sửa | Kiểm tra lại |
|---|---|---|---|
| [BE-001](BE-001.md) | L2 | OpenAPI liệt kê 503 và cả lỗi xác thực trên live. Header tra cứu chưa có trong tài liệu. Kiểm tra phiên bản dựa trên đường dẫn có cả tiền tố triển khai. | OpenAPI mô tả 200, 500 và header của cả hai tuyến, thêm 503 cho ready. Kiểm tra cả đường dẫn dưới `/shop`, phiên bản sai, sai phương thức và hai URL tài liệu. |
| [BE-002](BE-002.md) | L1 | Đặt tên DB test và URL test trùng dev vẫn được chấp nhận. Tên DB hệ thống, host trống, cổng 0 hoặc ngoài phạm vi và query đổi mật khẩu cũng lọt qua. | Từ chối cấu hình sai trước khi tạo engine. Thử trùng đích theo cả hai chiều. Kiểm tài khoản app, việc rollback và commit bằng PostgreSQL tạm. |
| [BE-002](BE-002.md) | L2 | Ghi đè riêng `POSTGRES_PORT` khiến URL nội suy trong tệp mẫu giữ cổng cũ. Chuyển qua ba URL phát sinh `ResourceWarning` từ psycopg dù các session đã đóng. | Áp dụng giá trị tiến trình ngay lúc nội suy. Đóng nhóm kết nối khi loại URL cũ và lúc dừng API. Tám lượt đồng thời cùng URL tạo một engine. Sau khi dọn, PostgreSQL báo 0 phiên app trên DB thử, không còn cảnh báo ở hai lượt cuối. |
| [BE-003](BE-003.md) | L2 | Tệp cấu hình không đọc được có thể gây lỗi nội bộ thay vì nhánh DB chưa sẵn sàng. Bản gốc chưa thử khôi phục sau mất kết nối. | Lỗi đọc tệp đã chuyển thành lỗi cấu hình. Đã kiểm riêng tệp sai mã hóa, chế độ bỏ qua tệp, DB sai đích, sai mật khẩu, cổng đóng và khôi phục URL. |
| [BE-004](BE-004.md) | L0 | Với khóa JSON lạ hoặc khóa động trong từ điển, lỗi 422 phản chiếu chuỗi tự đặt trong `fields.path`. Header tùy ý của ngoại lệ cũng đi thẳng ra ngoài. | Chỉ giữ tên trường tĩnh và chỉ số danh sách. Ví dụ `/items/0/quantity` vẫn hiện, khóa động dừng ở `/metadata`. Giới hạn 20 mục. Giữ đúng header giao thức theo trạng thái, bỏ header gỡ lỗi. |
| [BE-004](BE-004.md) | L2 | Ném `HTTPException(500)` cho mã `BAD_REQUEST`. | 500 và 502 trả `INTERNAL_ERROR`, 503 giữ mã phụ thuộc hoặc DB, chỉ 429 và 503 cho thử lại. |
| [BE-005](BE-005.md) | L0 | Tạo app rồi chạy Uvicorn, dùng tuyến thử ném ngoại lệ chứa lời chat giả. Log JSON sạch nhưng đầu ra tiến trình có traceback, nội dung lỗi, URL và query thô. | Xử lý ngoại lệ trước khi gửi header. Lọc access log trong lúc gửi header của API, giữ log của ứng dụng khác. Quét toàn bộ stdout và stderr của cả hai cách khởi động. Không thấy chuỗi giả riêng tư hoặc traceback ở các ca đã chạy. |
| [BE-005](BE-005.md) | L2 | Log của router lồng mất tiền tố `/api/v1`, lỗi máy chủ ghi ở mức info. | Dùng mẫu tuyến có tiền tố. Phương thức lạ ghi `OTHER`, đường dẫn lạ ghi `unmatched`. Các lỗi 5xx ghi mức error. |

Phép thử dùng dữ liệu tổng hợp. Các phát hiện riêng tư được tái hiện trên máy thử. Không có căn cứ kết luận dữ liệu người dùng thật đã bị ghi. Các tuyến gây lỗi chỉ có trong ứng dụng thử.

## Hồi quy thực tế

| Bộ kiểm tra | CPython 3.12.13 | CPython 3.14.5 |
|---|---|---|
| [API](../../../apps/api/tests) | 33/33 | 33/33 |
| Hạ tầng | 12/12 | 12/12 |
| Phase 1 | 17/17 | 17/17 |
| [Demo ngoại tuyến](../../../infra/tests/run_offline_api.py) | 34/34 | 34/34 |
| Tổng kiểm thử bên trên | **96/96** | **96/96** |
| [Uvicorn qua HTTP thật](../../../apps/api/tests/check_server.py) | 4/4 dòng log khớp ở CLI, 6/6 ở app tạo trước | 4/4 và 6/6 |
| [PostgreSQL tạm](../../../infra/tests/check_postgres.py) | 9/9 · PostgreSQL 17 với pgvector 1.0.0 · 104,334 giây | 9/9 · postgres:17.12-alpine · 77,937 giây |

Hai lượt DB dùng project, cổng và volume riêng. Mỗi bộ 9 ca gồm ba ca backend và sáu ca DB/OPS. Không có container, mạng hoặc volume `intentshop-review-*` còn lại sau lượt cuối. Cột thời gian là thời gian cả bộ kiểm tra trên máy này, không dùng để so tốc độ Python.

| Tình huống | GET live | GET ready | Trạng thái sau xử lý |
|---|---|---|---|
| DB test sẵn sàng | 200 | 200 | Tài khoản app chạy được `SELECT 1` |
| Thiếu URL hoặc cấu hình trùng đích | 200 | 503 | Không kết nối nhầm DB |
| Sai mật khẩu thử | 200 | 503 | Không trả thông tin kết nối |
| Không có máy chủ ở cổng thử | 200 | 503 | Mã `DATABASE_UNAVAILABLE` khớp request ID của phản hồi |
| Đặt lại URL hoạt động | 200 | 200 | Phục hồi trong cùng tiến trình |

Khi hai yêu cầu ghi song song đi qua FastAPI, hai mã tiến trình PostgreSQL khác nhau xác nhận có hai kết nối. Hàng của yêu cầu trả 500 được rollback. Chỉ hàng đã commit của yêu cầu trả 200 còn trong DB test. DB dev không có bảng thử. Hai log khớp mã và trạng thái của hai phản hồi.

## Đánh giá 13 chiều

| Chiều | Kết quả | Căn cứ |
|---|---|---|
| 1 · Yêu cầu | PASS | Đã kiểm từng tiêu chí và hồi quy cho BE-001 đến BE-005. |
| 2 · Mã nguồn | PASS | Ruff, định dạng thư mục API, ty trên hai môi trường, pip check, Compose config và kiểm tra bản vá đạt. |
| 3 · Dữ liệu | PASS | Tách DB dev/test, kiểm phiên bản migration, commit, rollback và phục hồi trong project tạm. |
| 4 · Hợp đồng | PASS | Kiểm hai đường dẫn v1, lỗi 4xx/5xx, OpenAPI, header tra cứu và trường validation. |
| 5 · Nghiệp vụ | N/A | Chưa có tuyến giỏ hàng, đơn hoặc sổ kho trong phần API này. |
| 6 · Giao diện | N/A | UI sản phẩm thuộc nhóm thẻ sau. Đã kiểm khả năng tải tài liệu API qua HTTP. |
| 7 · Quyền | PASS | Giới hạn ở quyền DB. Kiểm app role thực, từ chối URL admin và migration. Quyền người dùng thuộc M03. |
| 8 · Riêng tư | PASS | Quét log JSON, đầu ra Uvicorn, body và header lỗi bằng dữ liệu giả. |
| 9 · Đồng thời | PASS | 24 yêu cầu hỗn hợp có 24 ID riêng, mỗi ID khớp đúng một log. Hai giao dịch song song độc lập. |
| 10 · AI | N/A | Năm thẻ không sử dụng mô hình. Demo hồi quy chạy ngoại tuyến. |
| 11 · Hiệu năng | PASS | Kiểm thời lượng log. Trong hai lượt DB cuối, ready ở cổng đóng mất khoảng 2,05 giây. Chưa đo tải sản xuất. |
| 12 · Phục hồi | PASS | Sau 500 gọi lại live được 200. Sau khi sửa URL, ready về 200. Dọn kết nối và tài nguyên tạm đạt. |
| 13 · Hồi quy | PASS | Hai bản Python, hai cấu hình DB, 450 mã thẻ, truy vết Q01–Q10 và tự kiểm chia tập đều đạt. |

## Chạy lại

Từ gốc kho, chọn Python trong môi trường đã cài [các gói đã ghim](../../../IntentShop-Gemini/requirements.txt). Lần này dùng môi trường 3.12.13 của lượt OPS và môi trường 3.14.5 trong kho. Chạy lại các lệnh sau trên từng phiên bản.

~~~powershell
python -m pip check
python -X utf8 -B -W error::ResourceWarning -m unittest discover -s apps/api/tests
python -X utf8 -B apps/api/tests/check_server.py
python -X utf8 -B -m unittest discover -s infra/tests -q
python -X utf8 -B -m unittest discover -s IntentShop-Gemini -p test_phase1.py -q
python -X utf8 -B infra/tests/run_offline_api.py
uvx ty check --python (Get-Command python).Source --extra-search-path apps/api apps/api/app apps/api/tests infra/tests/check_postgres.py
~~~

Để chạy hai cấu hình Docker, dùng hai phiên PowerShell tách biệt. Ở phiên 3.12 đặt `$env:REVIEW_PGVECTOR = '1'`. Ở phiên 3.14 dùng cấu hình mặc định. Lệnh tích hợp cho mỗi phiên là `python -X utf8 -B -W always::ResourceWarning infra/tests/check_postgres.py`.

~~~powershell
uvx ruff check apps/api infra/tests/check_postgres.py
uvx ruff format --check --line-length 100 apps/api/app apps/api/tests
docker compose --env-file infra/.env.example -f infra/compose.yaml --profile check config --quiet
python -X utf8 -B IntentShop-Gemini/check.py
python -X utf8 -B IntentShop-Gemini/check_traceability.py
python -X utf8 -B IntentShop-Gemini/check_split.py self-test
git diff --check
~~~

**Kết luận** · 10 PASS, 3 N/A. Đề nghị nghiệm thu bản sửa. Không còn lỗi L0/L1 đã tái hiện trong phạm vi này. T01–T34 của ứng dụng đầy đủ vẫn **NOT RUN**. Khi phản hồi đã bắt đầu truyền, không thể đổi trạng thái HTTP sang 500. Ca lỗi 500 qua Uvicorn ở trên xảy ra trước khi gửi header.

**Hoàn tác** · Đối chiếu mốc `3cccbd9` và hoàn tác riêng bản sửa API, kiểm thử và tài liệu. Không cần hạ migration hoặc phục hồi volume. Nếu quay về mốc cũ, tránh dùng dữ liệu riêng trong lúc diễn tập lỗi vì mốc đó từng ghi nội dung ngoại lệ.
