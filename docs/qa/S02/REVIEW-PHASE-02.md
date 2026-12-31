# Rà soát Phase 2 · Nền tảng ứng dụng

**GO · Đã xác minh lại sau lượt kiểm thử độc lập** · 2026-12-31 · Người rà soát · Codex · [M02, S02](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#m02) · Commit trước khi xác minh `2f44ace`

Đã đối chiếu 25/25 thẻ, 98 mục đã tích của các thẻ và 13 chiều. Lượt dựng sạch ban đầu đạt 135/135 kiểm thử. Clone GitHub mới với `core.autocrlf=true` đạt 15/15 bước. P2-08 đã được thử trên clone cũ, sau đó người dùng tự chạy lại dựng sạch Windows đạt 15/15 bước, 137/137 kiểm thử và production build. Cả hai cấu hình PostgreSQL đạt 10/10 ca mỗi cấu hình. Người dùng cũng đã chạy trang qua DB sẵn sàng, dừng và phục hồi.

- [x] Bản trước đã được người dùng nghiệm thu, NT-02 và G02 đã GO tại `604afe1`.
- [x] P2-08 đã sửa. Trên clone cũ của người dùng, kiểm chứng hàm copy sinh 165 tệp với `tsconfig.json` 27 LF, 0 CRLF. Cài web trong bản sao và `npm run check` đạt 28/28.
- [x] Người dùng xác minh checker mới bằng lượt dựng sạch trên clone Windows đã sửa, rồi chạy đủ chu kỳ DB dừng/phục hồi trên trang.
- [x] Nghiệm thu lại bản sửa P2-08, NT-02 và G02 ngày 2026-12-31.

Lượt người dùng hiển thị “Tạm thời không kết nối” cùng mã `3bf0db06a23240639b38d1fdf6e86080`; sau khi bật PostgreSQL cùng project Compose, trang trở lại “Sẵn sàng”. Probe sau phục hồi trả 200 cho API live, API ready và web ready. Chi tiết ở [NT-02](NT-02.md#lượt-dựng-sạch-và-trình-duyệt-do-người-dùng-chạy). G02 được xác nhận GO; tiến độ thẻ giữ nguyên 50/450 và DB-006 chưa bắt đầu.

Các quyết định GO tại `6c81219` và `fb20289` thuộc lần trước. Theo [Phụ lục D](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#eval), mở lại hai cổng chịu ảnh hưởng, giữ 50/450 thẻ DONE. DB-006 chưa bắt đầu. Các số liệu trong từng biên bản cũ phản ánh đúng mốc chạy ghi trên biên bản đó.

## Lỗi và khoảng trống đã xử lý

| Mã | Mức | Biểu hiện và nguyên nhân | Sửa và kiểm tra lại |
|---|---|---|---|
| P2-01 | L2 | Ghi đè cổng từ 55432 sang 55888 làm API và Alembic đọc ra hai cổng khác nhau. Alembic vẫn nạp tệp khi đã yêu cầu bỏ qua. Các lớp kiểm tra role và tham số URL khác nhau. | [API](../../../apps/api/app/database.py) và [Alembic](../../../IntentShop-Gemini/migrations/env.py) dùng chung quy tắc, vẫn chọn đích và tài khoản riêng. Kiểm tra CLI ngoại tuyến với tệp UTF-8 có BOM, ghi đè cổng, bỏ qua tệp, role trùng hoặc dành riêng, sai đích và tham số kết nối bị cấm. |
| P2-02 | L2 | Bản sao sạch đếm hai lần tệp chạy kiểm thử và có thể nhận URL migration cùng cấu hình Python, AI của máy. | [Bộ dựng sạch](../../../infra/tests/check_fresh_install.py) lấy danh sách Git một lần, loại biến liên quan. Thử với dữ liệu giả và dựng sạch toàn bộ. |
| P2-03 | L2 | Khi yêu cầu kiểm tra DB bị hủy vì quá hạn, màn hình có thể giữ trạng thái cũ. Mã tra cứu thay đổi mỗi lần tự kiểm tra. Phản hồi 202 có thể bị coi là sẵn sàng. | Chỉ nhận 200 với nội dung đúng. Sau 7 giây báo mất kết nối, bỏ qua kết quả muộn, không gọi chồng, giữ mã hợp lệ đầu tiên đến khi hồi phục. Ưu tiên mã từ header API. Thử cả khi đóng màn hình. |
| P2-04 | L2 | Kiểm tra địa chỉ bị cấm có thể đạt nhầm vì lỗi khẳng định bên trong hàm gửi bị bắt và đổi thành 503. | [Kiểm thử chuyển tiếp](../../../apps/web/tests/readiness-route.test.mjs) đếm số lần gọi từ ngoài, xác nhận bằng 0 cho địa chỉ, nguồn và host không hợp lệ. |
| P2-05 | L1 tiềm ẩn với điều kiện lọc và giá hiển thị | [Client](../../../apps/web/lib/api-client.ts) có thể nhận phản hồi mẫu sai tổng tiền, thiếu chuột, sai số dư, mâu thuẫn GPU hoặc vượt giới hạn thông số. Chưa có giao dịch thật trong M02. | Đối chiếu với [quy tắc demo](../../../IntentShop-Gemini/app.py). Thử trần riêng máy và cả bộ, dưới trần và bằng trần, không giới hạn, số dư 0, mục đích Unicode, phủ định GPU và các giá trị biên. |
| P2-06 | L2 | [Sổ ca](../../../IntentShop-Gemini/acceptance.csv) ghi T01 chưa chạy dù M02 chịu trách nhiệm. Biên bản cũ gộp T01 vào phần mua hàng về sau. CI và dựng sạch chưa kiểm tra bàn giao giữa hai giai đoạn. | Chạy T01 thật và ghi bằng chứng. Cập nhật checker đọc số liệu từ sổ. [Kiểm tra kế hoạch](../../../IntentShop-Gemini/test_phase1.py) đối chiếu thẻ, tài liệu, cổng và yêu cầu T01 PASS khi NT-02 GO. Thử sổ cũ đã phát hiện lệch. |
| P2-07 | L2 | Chạy độc lập với cổng Docker tự cấp, khi khởi động lại cổng đổi từ 32775 sang 32776, API vẫn gọi cổng cũ nên trả 503. Trong cả bộ, OPS-005 đã đặt cổng cố định trước T01 nên che lỗi này. | [Bộ kiểm tra DB](../../../infra/tests/check_postgres.py) chọn cổng trống riêng từ đầu và xác nhận cổng giữ nguyên sau khởi động lại. Đã chạy riêng T01, cả hai bộ DB và một vòng trên trình duyệt. |
| P2-08 | L2 · ĐÃ SỬA | Clone trước khi có quy tắc EOL vẫn giữ CRLF trong thư mục làm việc sau `git pull`, dù commit mới đặt thuộc tính LF. Checker chép nguyên tệp CRLF vào bản tạm nên Biome dừng. | Checker lấy nội dung đã lọc từ Git index thay vì EOL còn sót trong checkout cũ. Trên clone của người dùng, bản sao sạch tạo 165 tệp, `tsconfig.json` có 27 LF và 0 CRLF; npm check đạt 28/28. Có regression test xác nhận. |

Trong quá trình sửa, lần kiểm kiểu đầu phát hiện khai báo sản phẩm làm mất kiểu của các trường gợi ý. Đã dùng kiểu sinh từ OpenAPI và chạy lại cả hai lượt cài web. Kiểm tra TypeScript và dựng Next.js dùng chung thư mục sinh tự động nên chạy tuần tự trong cùng bản sao. Đã cập nhật kiểm tra nơi đọc URL migration và cô lập dữ liệu giả để kiểm tra biến môi trường không làm thay đổi cấu hình Git của tiến trình.

## Đối chiếu từng thẻ

| Thẻ | Kết quả tại lần rà soát |
|---|---|
| [DB-001](DB-001.md) | PASS · DB dev và test riêng. Reset chỉ thay DB test, kiểm tra đối chiếu phát hiện khi chưa nâng phiên bản lại. |
| [DB-002](DB-002.md) | PASS · App có quyền dữ liệu, bị chặn DDL. Migration và admin tách biệt. Thử mật khẩu sai, role dành riêng và cấp quyền lặp. |
| [DB-003](DB-003.md) | PASS · Nâng cấp lặp giữ `db003_baseline`. Kiểm tra đích, version và quyền trên bảng phiên bản. |
| [DB-004](DB-004.md) | PASS · Bản thường báo thiếu pgvector trước khi lập chỉ mục. Bản có pgvector phân biệt chưa bật với đã bật. |
| [DB-005](DB-005.md) | PASS · Bản phục hồi khớp dữ liệu gốc. Thử tệp hỏng và dọn DB tạm sau lỗi. |
| [OPS-001](OPS-001.md) | PASS · Thử khởi tạo, chạy lại và từ chối xung đột đường dẫn. |
| [OPS-002](OPS-002.md) | PASS · Mẫu không có khóa thật. Kiểm tra Git bỏ qua cấu hình cục bộ, bộ dựng loại các biến riêng. |
| [OPS-003](OPS-003.md) | PASS · Hai môi trường mới từ requirements.txt, mỗi môi trường 24 gói, danh sách trùng nhau, pip check đạt và demo 34/34 ở cả hai. |
| [OPS-004](OPS-004.md) | PASS · Hai lượt npm ci độc lập, npm ls và kiểm tra web đạt. Lockfile không đổi. |
| [OPS-005](OPS-005.md) | PASS · Thử cổng bận, đổi cổng, tạo lại container, kiểm tra bốn URL, dữ liệu và kết nối dịch vụ. |
| [BE-001](BE-001.md) | PASS · Kiểm tra tiền tố phiên bản, tuyến sai, phản hồi 404 và lỗi qua Uvicorn. |
| [BE-002](BE-002.md) | PASS · Hai giao dịch HTTP song song, một lỗi và một thành công, không lẫn dữ liệu. |
| [BE-003](BE-003.md) | PASS · Live độc lập với DB. Ready theo đúng chu kỳ T01. |
| [BE-004](BE-004.md) | PASS · Mã lỗi và mã tra cứu trong JSON khớp header. Không gửi chi tiết DB lên màn hình. |
| [BE-005](BE-005.md) | PASS · Hai cách khởi chạy Uvicorn cho 4 và 6 phản hồi khớp log đã lọc. Mã trên trang thật tìm thấy trong log 503. |
| [UI-001](UI-001.md) | PASS · Kiểm tra trang tiếng Việt, bàn phím và chiều rộng ở 320, 360, 1280 px. |
| [UI-002](UI-002.md) | PASS · Phân biệt giá 0 đ với “Chưa rõ”, kiểm tra tiền, đơn vị, giá trị thiếu và sai. |
| [UI-003](UI-003.md) | PASS · Kiểu khớp OpenAPI, thay schema hoặc thay client riêng đều làm kiểm tra thất bại như mong đợi. |
| [UI-004](UI-004.md) | PASS · Hủy trước gửi, đang nhận và khi đọc JSON. Chặn cập nhật muộn, phản hồi sai số tiền và sai điều kiện. |
| [UI-005](UI-005.md) | PASS · Rỗng, đang gửi, lỗi 503, thử lại bằng Enter, thành công và 422 quay về ô sửa. |
| [QA-001](QA-001.md) | PASS · Dừng và khởi động lại PostgreSQL thật. Trang báo lỗi, hiện mã, tự hồi phục và giữ kết quả demo. |
| [QA-002](QA-002.md) | PASS · Ruff, mypy API và demo, Biome, TypeScript và kiểm thử đạt. Lỗi lint, kiểu và test cố ý đều bị chặn. |
| [QA-003](QA-003.md) | PASS cục bộ · Đã kiểm tra cấu hình CI và thử lệch hợp đồng, lệch lockfile. GitHub Actions cho bản sửa chưa chạy vì chưa push. |
| [QA-004](QA-004.md) | PASS · Cài sạch 15 bước, không cần thao tác tay. Thời gian từng lệnh ở dưới. |
| [QA-005](QA-005.md) | PASS · Còn 400 thẻ, 14 sprint, 28 tuần theo lịch gốc. 15 giờ/tuần cho 420 giờ, chia 336 giờ việc và 84 giờ dự phòng. Nếu giảm còn 12 giờ/tuần từ S03, cùng khối lượng giả định cần 35 tuần nữa. Chưa có nhật ký giờ thực. |

## T01 và giao diện

Dùng dữ liệu tổng hợp, API chính trỏ vào DB test của project Compose riêng. Demo chạy cục bộ, Next.js chạy từ bản production. Đối chiếu [T01 trong NT-02](NT-02.md#t01) với kết quả sau.

| Trạng thái | Live | Ready API | Ready web | Trên cùng trang |
|---|---:|---:|---:|---|
| Đã kết nối | 200 | 200 | 200 | “Sẵn sàng”, nhập 50 ký tự. |
| Dừng PostgreSQL | 200 | 503 | 503 | “Tạm thời không kết nối”. Mã `b88e8f7de20e462ab3668e8fa115086d` khớp một dòng 503 trong log API và giữ ổn định qua các lần kiểm tra. Gửi bằng bàn phím vẫn nhận “Đã nhận nhu cầu.” |
| Bật lại cùng cổng | 200 | 200 | 200 | Tự trở lại “Sẵn sàng”, bỏ mã cũ, giữ 50 ký tự và kết quả. Không tải lại trang. |

Khi hiện mã và sau phục hồi, chiều rộng nội dung bằng chiều rộng hiển thị, lần lượt 305/305, 345/345 và 1265/1265 px với khung 320, 360 và 1280 px. Không tràn ngang.

Thử riêng trên 360 px với dịch vụ mô phỏng ba phản hồi. Lần đầu 503 giữ tiêu điểm ở “Thử lại”. Một lần Enter phát đúng một POST mới, trả 200 và hiện câu hỏi bổ sung. Đổi nội dung và gửi lần thứ ba nhận 422, trả tiêu điểm về ô nhập và chặn gửi lại cho tới khi sửa. Ba lần đều chỉ chuyển trường văn bản, không chuyển cookie và không hiện thông báo nội bộ.

## Cài sạch và hồi quy của bản review trước

Windows, Python 3.14.5, Node 24.18.0, npm 11.16.0. Chạy `py -B infra/tests/check_fresh_install.py` từ gốc kho. Bản sao tạm có 164 tệp nguồn tại thời điểm chạy, bỏ qua .env, môi trường ảo và node_modules. Các lệnh chạy ở gốc bản sao, riêng bước 10 trong IntentShop-Gemini. Python từ bước 3 dùng môi trường vừa tạo. Tổng 413,194 giây theo đồng hồ của bộ đo, chưa tính 0,781 giây sao chép. Một số bộ kiểm tra độc lập chạy đồng thời nên thời lượng này chỉ dùng để ghi nhận lần chạy.

| Bước | Lệnh | Mã thoát | Giây |
|---:|---|---:|---:|
| 1 | `python -m venv IntentShop-Gemini/.venv` | 0 | 19,904 |
| 2 | `git init --quiet` | 0 | 1,333 |
| 3 | `python -B infra/scripts/init_workspace.py` | 0 | 0,656 |
| 4 | `python -B IntentShop-Gemini/check.py` | 0 | 0,554 |
| 5 | `python -m pip install -r IntentShop-Gemini/requirements-dev.txt` | 0 | 76,309 |
| 6 | `npm --prefix apps/web ci --include=dev --ignore-scripts --no-audit --no-fund` | 0 | 102,981 |
| 7 | `npm --prefix apps/web run check` | 0 | 26,689 |
| 8 | `python -m ruff check apps/api IntentShop-Gemini infra` | 0 | 1,037 |
| 9 | `python -m mypy apps/api` | 0 | 29,615 |
| 10 | `python -m mypy app.py provider.py run_live.py` | 0 | 13,276 |
| 11 | `python -X utf8 -B -m unittest discover -s IntentShop-Gemini -p test_phase1.py -v` | 0 | 1,687 |
| 12 | `python -B -m unittest discover -s apps/api/tests -v` | 0 | 7,834 |
| 13 | `python -X utf8 -B infra/tests/run_offline_api.py` | 0 | 11,934 |
| 14 | `python -B -m unittest discover -s infra/tests -v` | 0 | 18,480 |
| 15 | `npm --prefix apps/web run build` | 0 | 100,903 |

**135/135** gồm 28 web, 19 kiểm tra kế hoạch và bằng chứng, 35 API, 34 demo ngoại tuyến, 19 hạ tầng. Không cộng các lượt chạy lặp, bộ DB hay quan sát trình duyệt vào con số này.

| Kiểm tra riêng | Kết quả |
|---|---|
| [Hồi quy PostgreSQL](../../../infra/tests/check_postgres.py) theo [hướng dẫn](../../../infra/README.md) | PostgreSQL 17.12 Alpine 10/10 trong 115,079 giây. pgvector 1.0.0 PG17 10/10 trong 125,690 giây. T01 chạy riêng đạt 1/1 trong 28,882 giây. |
| [Kiểm tra khóa web](../../../infra/tests/check_web_lock.py) | 1/1 trong 333,672 giây. SHA-256 `4cb3e65676016979de3e39631ec68dcd725659acfa905a7d7b6812572613f006`. |
| [Kiểm tra máy chủ](../../../apps/api/tests/check_server.py) | PASS · 10 phản hồi HTTP khớp nhật ký JSON. |
| [Truy vết](../../../IntentShop-Gemini/check_traceability.py) và [chia tập](../../../IntentShop-Gemini/check_split.py) | PASS · T01 PASS, T02–T34 NOT RUN. Q01–Q10 giữ nguyên vì T01 là ca hệ thống riêng. Tự kiểm tra chia 60 nhóm thành 24 phát triển và 36 kiểm tra đạt. |

## Đánh giá 13 chiều

| Chiều | Kết quả | Căn cứ và giới hạn |
|---|---|---|
| Yêu cầu | PASS | 25 biên bản khớp thẻ, thứ tự, phụ thuộc và trạng thái. Đã đối chiếu 326 liên kết nội bộ trong 35 tệp, gồm phần M02 của kế hoạch, các biên bản S02, INI-014 và hướng dẫn hạ tầng. Ngoại lệ người thử độc lập vẫn tách riêng ở NT-02. |
| Mã nguồn | PASS | Lint, kiểu, cấu hình CI và bản dựng đạt trên máy. |
| Dữ liệu | PASS | Kiểm tra quyền dữ liệu, phiên bản, khôi phục, tiền và dữ kiện thiếu. |
| Hợp đồng | PASS | Kiểu OpenAPI, dữ liệu sai, mã lỗi và mã tra cứu. |
| Nghiệp vụ | PASS trong demo | Tổng máy và chuột, trần giá, số dư và điều kiện. Chưa có giao dịch sản phẩm. |
| Giao diện | PASS | Ba kích thước, bàn phím, chờ, lỗi, thử lại và hồi phục. |
| Quyền | PASS trong M02 | Role DB, giới hạn chuyển tiếp. Tài khoản A/B và quản trị thuộc M03. |
| Riêng tư | PASS | Không chuyển cookie, lọc log, loại cấu hình cục bộ khỏi bản dựng sạch. |
| Đồng thời | PASS | Giao dịch song song, ngăn yêu cầu kiểm tra chồng và phản hồi muộn. |
| AI | N/A với dịch vụ thật | Chỉ dùng demo cục bộ và dữ liệu mô phỏng, chưa đánh giá nhà cung cấp. |
| Hiệu năng | PASS trong QA-004 | Đo thời gian từng bước. Chưa đo tải sản phẩm hay p95. |
| Phục hồi | PASS | T01, mất DB, quá hạn, lỗi 503, dữ liệu sao lưu hỏng. |
| Hồi quy | PASS | 135 kiểm thử ngoại tuyến trong bản dựng, hai cấu hình DB, kiểm thử âm và trình duyệt. |

**Tổng lượt rà soát kỹ thuật của Codex** · 12 PASS trong phạm vi M02, 1 N/A. Lượt độc lập do người dùng thực hiện sau P2-08 đạt dựng sạch và quan sát lỗi/phục hồi trên trang như ghi tại [NT-02](NT-02.md). Không suy rộng kết quả sang T02–T34 hay dịch vụ AI thật.

**Nghiệm thu lại** · NT-02 và G02 GO ngày 2026-12-31 sau khi người dùng chạy bản dựng sạch Windows và xác nhận DB dừng/bật lại trên trang. Ngoại lệ người thử độc lập của lần nghiệm thu trước đã được khép lại. Không có thay đổi mã nguồn trong lượt này.

**Hoàn tác** · Nếu cần, khôi phục theo nhóm thay đổi so với `fb20289`, giữ cặp cấu hình Alembic và hàm đọc URL đồng bộ. Chạy lại nhóm liên quan và T01 trước khi xét cổng. Giữ lịch sử bằng chứng, ghi thêm kết quả mới nếu khác. Không có migration mới. Đã dọn dịch vụ và volume thử, giữ nguyên PostgreSQL hiện có.
