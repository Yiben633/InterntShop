# Rà soát Phase 3 · Tài khoản và phân quyền

**REVIEW · 2027-01-01** · Codex rà soát từ `d64152d` · [M03 và S03](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#m03) · [NT-03](NT-03.md) · [G03](G03.md)

Giữ 25/25 thẻ M03 DONE, tổng 75/450. NT-03 và G03 mở lại cho bản sửa theo [quy tắc sau nghiệm thu](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#eval). Các biên bản gốc giữ bằng chứng và quyết định của người dùng cho bản trước.

## Phát hiện và cách kiểm tra lại

| Mã | Quan sát trước sửa | Cách sửa và kiểm tra |
|---|---|---|
| P3-01 · L0 · Riêng tư | A nhập nhu cầu ở trang chủ. Sau khi A đăng xuất và B đăng nhập từ tab khác, trang chủ còn cả nội dung A và kết quả phân tích. Khi rời trang cũng còn bản nháp. Ca T02 cũ chỉ kiểm hồ sơ, biểu mẫu tài khoản và quyền. | [Trang chủ](../../../apps/web/components/intent-request-panel.tsx) hủy yêu cầu, xóa nội dung và kết quả khi nhận tín hiệu đổi phiên hoặc `pagehide`. Kiểm tra cả kết quả có sẵn và yêu cầu đang chờ. Bản nháp chưa gửi sẽ mất khi rời trang. |
| P3-02 · L0 · Chọn phiên | Cùng một yêu cầu có hai cookie phiên, API đọc được hồ sơ (200), web từ chối (401). Cách đọc cookie dạng từ điển làm mất dấu tên trùng. | [API](../../../apps/api/app/api/v1/auth.py) và [web](../../../apps/web/lib/session-bridge.ts) chỉ nhận một giá trị chuẩn. Đảo thứ tự buyer và admin, lặp cùng giá trị, tách hai dòng, thêm dấu nháy hoặc khoảng trắng bất thường. Đọc trả 401, logout trả 204 và cả hai phiên riêng vẫn hợp lệ. |
| P3-03 · L2 · Đồng bộ quyền | Tab A nhận 403 sau hạ quyền hoặc 401 sau thu hồi. Tab B vẫn hiện nút quản trị. Tab ẩn cũng tự tải lại hồ sơ khi đổi tài khoản ở tab khác. API vẫn kiểm quyền. | [Hồ sơ](../../../apps/web/components/account-panel.tsx) phát tín hiệu khi phát hiện thay đổi. Tab nhận kiểm tra lại qua `/me` và không phát ngược. Tab ẩn xóa hồ sơ, đợi hiện lại mới đọc. |
| P3-04 · L2 · Phản hồi xác thực | Web có thể công nhận đăng nhập với cookie đã hết hạn hoặc báo đăng xuất thành công với cookie xóa thiếu hay không hợp lệ. API trả lỗi 401 thiếu chỉ thị bộ nhớ đệm. | Kiểm tra thuộc tính cookie đăng nhập và yêu cầu đúng một cookie xóa ở 204. Chỉ trả cookie xóa chuẩn và giữ Secure khi có. Phản hồi lỗi API dùng `no-store` như web. Kiểm tra cả cookie xóa có dấu nháy của API và cookie sai. |
| P3-05 · L2 · Lỗi phụ thuộc | Khi nhận 503 `DEPENDENCY_UNAVAILABLE`, cả đăng ký và đăng nhập đều đề nghị người dùng kiểm tra thông tin. | [Hai biểu mẫu](../../../apps/web/components/use-credentials.ts) cùng nhận biết ba mã dịch vụ gián đoạn. Kiểm tra thông báo thử lại sau, đối chiếu 401, 409 và 422. |
| P3-06 · L2 · Cô lập bài thử | Chạy BE-008 rồi DB-010 hai lần trong một môi trường làm phép đếm phiên đang hoạt động nhận 2 thay vì 1. Xóa người dùng B để thử nạp thiếu cũng có thể vướng khóa ngoại. | [Bộ thử PostgreSQL](../../../infra/tests/check_postgres.py) đối chiếu ba ID mới, xác minh các phiên cũ nguyên vẹn. Tạm đổi email B trong DB thử và phục hồi theo ID, hoàn nguyên cả vai trò khi thử xung đột. Cùng chuỗi đạt 3/3 trong 58,342 giây. |
| P3-07 · L3 · Truy vết | Biên bản NT-03 nhầm BE-008 thành DB-008. G03 trỏ đến G13 không tồn tại. Hai báo cáo cũ còn nhãn REVIEW dù nhóm DB và UI đã nghiệm thu. | Sửa nguồn tham chiếu và trạng thái lịch sử. Thêm bài kiểm tra đồng bộ thẻ, biên bản, cổng và bằng chứng T02 trong [bộ kiểm kế hoạch](../../../IntentShop-Gemini/test_phase1.py). |

**Hồi quy bổ sung P3-03** · Lượt sửa đầu bỏ qua việc đọc hồ sơ khi tab ẩn nhưng quên rằng tab đã nhận tín hiệu. Khi hiện lại sau khi bị hạ quyền, tab phát lại tín hiệu cũ làm mất bản nháp vừa gõ. Bản sửa tiếp theo ghi nhận tín hiệu ngay khi nhận, kể cả trước khi đọc lại hồ sơ. Bài thử kiểm tra nội dung mới được giữ và không có tín hiệu lặp.

## Đối chiếu đủ 25 thẻ

Đã kiểm 100 ô thuộc 25 thẻ và các liên kết đến biên bản. UI-006, UI-007 và UI-008 đã có xác nhận trong biên bản ngày 2027-01-01. Bổ sung ba ô còn thiếu theo các quyết định đó. Giữ riêng ô chờ nghiệm thu bản sửa.

| Thẻ | Kết quả rà soát và điểm nối với thẻ khác |
|---|---|
| [DB-006](DB-006.md) | PASS · Email chuẩn hóa duy nhất, kể cả hai yêu cầu đồng thời của INT-002. |
| [DB-007](DB-007.md) | PASS · DB chỉ nhận buyer và admin. Tài khoản mới mặc định buyer như BE-015. |
| [DB-008](DB-008.md) | PASS · Khóa ngoại chặn phiên mồ côi. Hạn phiên được kiểm tra khi đọc hồ sơ. |
| [DB-009](DB-009.md) | PASS · Chỉ mục hợp lệ. Phiên hết hạn và bị thu hồi đều bị loại khỏi truy vấn hoạt động. |
| [DB-010](DB-010.md) | PASS · Nạp lặp, nạp song song và nạp bù giữ A, B và admin đúng vai trò trên dev và test tạm. Xem P3-06. |
| [BE-006](BE-006.md) | PASS · 422 chỉ đúng trường email hoặc mật khẩu sai. UI-006 giữ trường hợp lệ. |
| [BE-007](BE-007.md) | PASS · Hash xác minh được. Phản hồi không chứa mật khẩu hay hash, email trùng trả 409. |
| [BE-008](BE-008.md) | PASS · Đăng nhập đúng tạo phiên mới. Sai mật khẩu, email lạ và thiếu hash cùng lỗi 401. |
| [BE-009](BE-009.md) | PASS · Hồ sơ chỉ gồm id, email, role. Phiên thiếu, mơ hồ, hết hạn hoặc đã thu hồi trả 401. |
| [BE-010](BE-010.md) | PASS · Logout lặp trả 204. Phiên cũ không đọc được hồ sơ. Phiên khác của cùng người dùng còn hiệu lực. |
| [BE-011](BE-011.md) | PASS · Kiểm tra HttpOnly, SameSite, Path, HTTPS, chính sách Secure sau proxy và xử lý cookie xóa. |
| [BE-012](BE-012.md) | PASS · Thiếu hoặc sai Origin bị từ chối trước khi thay đổi dữ liệu. |
| [BE-013](BE-013.md) | PASS · Quá ngưỡng trả 429 và Retry-After, thử lại được sau thời gian chờ. Giới hạn hiện tính theo tiến trình. |
| [BE-014](BE-014.md) | PASS · API kiểm tra vai trò trong DB. Khách 401, buyer 403, admin 200, hạ quyền 403 ngay lần kiểm tra kế tiếp. |
| [BE-015](BE-015.md) | PASS · Tự gửi role bị từ chối, không tạo tài khoản có quyền quản trị. |
| [UI-006](UI-006.md) | PASS · Lỗi theo trường, tránh gửi lặp, báo đúng khi dịch vụ đăng ký gián đoạn. |
| [UI-007](UI-007.md) | PASS · Chỉ trở về đường dẫn nội bộ hợp lệ, chặn chuyển ra ngoài và vòng lặp đăng nhập. |
| [UI-008](UI-008.md) | PASS · Menu theo vai trò hiện tại. Khi một tab phát hiện hạ quyền, tab còn lại cũng bỏ nút quản trị. |
| [UI-009](UI-009.md) | PASS · Phiên hết hiệu lực có lối đăng nhập lại. Thử lại chỉ đọc hồ sơ, không tự lặp lệnh ghi. |
| [UI-010](UI-010.md) | PASS · Kiểm tra đổi tài khoản với tab hồ sơ, đăng ký và trang chủ, kể cả dữ liệu đến muộn. |
| [INT-001](INT-001.md) | PASS · Chrome đăng ký, đăng nhập, đọc hồ sơ, đăng xuất rồi dùng lại cookie cũ bị từ chối. |
| [INT-002](INT-002.md) | PASS · Hai đăng ký đồng thời cùng email chỉ có một chủ sở hữu trong PostgreSQL. |
| [INT-003](INT-003.md) | PASS · Hai ngữ cảnh Chrome tách cookie đăng nhập cùng tài khoản. Đăng xuất ở ngữ cảnh thứ nhất, đọc hồ sơ nhận 401 ở đó và 200 ở ngữ cảnh thứ hai, tải lại vẫn đúng người. |
| [INT-004](INT-004.md) | PASS · Thu hồi tại DB khi hai tab cùng mở. Cả tab nhận 401 trực tiếp và tab nhận tín hiệu đều bỏ hồ sơ cũ. |
| [INT-005](INT-005.md) | PASS · 360 px, kiểm tra bàn phím, lỗi và nút gửi. Đối chiếu thêm ở 1440 px. |

<a id="t02"></a>

## T02 · A đăng xuất, B đăng nhập trên cùng trình duyệt

Đối chiếu [ca T02 trước](REVIEW-UI-006-010.md#t02) với bản dựng Next.js production, FastAPI chạy bằng Uvicorn, PostgreSQL 17.12 cô lập và Chrome 159.0.8154.113. Chỉ dùng danh tính tổng hợp.

1. Mở hồ sơ A ở hai tab. Đăng xuất trả 204. Tab cũ và yêu cầu dùng lại cookie A đều bị từ chối với 401. Sau đăng nhập B, hai tab chỉ hiện B, kể cả khi quay lại từ danh mục. B không có nút quản trị. Gọi API quản trị bằng phiên B nhận 403.
2. Mở thêm trang chủ ở 360 px, nhập nhu cầu A và đợi hiển thị kết quả. Đăng xuất A rồi đăng nhập B từ tab khác. Ô nhập trống, kết quả A biến mất. Dùng phản hồi mô phỏng cho phân tích nhu cầu, dùng API và DB thật cho xác thực.
3. [Bài thử trình duyệt độc lập với DB](../../../apps/web/scripts/check-session-sync.mjs) kiểm tra việc hủy yêu cầu phân tích chưa xong, rời trang rồi Quay lại, hạ quyền và thu hồi khi hai tab đang mở. Lượt này mô phỏng API và kiểm tra số lần đọc hồ sơ để phát hiện vòng lặp giữa các tab.
4. Đổi vai trò admin sang buyer trực tiếp trong DB thử. Tab thứ nhất kiểm tra quyền nhận 403, tab thứ hai đọc `/me` nhận 200 với vai trò buyer. Sau khi khôi phục vai trò và thu hồi phiên tại DB, cả hai nhận 401. Số nút quản trị còn ở tab thứ hai đều bằng 0. Việc cập nhật diễn ra khi có tab phát hiện thay đổi qua API. Không có cơ chế đẩy từ máy chủ.
5. Mô phỏng sự kiện ẩn tab hồ sơ rồi đăng nhập tài khoản khác. Không thấy hồ sơ trong DOM và không có yêu cầu đọc mới khi tab ẩn. Khi hiện lại, tab chỉ hiển thị người vừa đăng nhập. Gửi cookie trùng tới cả hai đầu đọc hồ sơ đều nhận 401 và `Cache-Control: no-store`.

Để chạy lại bài thử ở bước 3 trên Windows, dùng bản dựng `npm --prefix apps/web run build`, khởi động web bằng `npm --prefix apps/web run start -- --hostname 127.0.0.1 --port 3000` rồi dùng cửa sổ PowerShell thứ hai tại gốc repo. Cần Chrome và Playwright. Có thể cài công cụ vào thư mục tạm, giữ nguyên các tệp phụ thuộc của ứng dụng.

```powershell
$qa = Join-Path $env:TEMP "intentshop-phase3-browser"
npm install --prefix $qa --no-save --no-package-lock playwright@1.66.1
$env:NODE_PATH = Join-Path $qa "node_modules"
node apps/web/scripts/check-session-sync.mjs http://127.0.0.1:3000
```

## Đánh giá 13 chiều

| Chiều | Kết quả | Bằng chứng và giới hạn |
|---|---|---|
| Yêu cầu | PASS | Đối chiếu 25 thẻ và T02 với luồng DB → API → web → tích hợp. |
| Mã nguồn | PASS | Ruff, mypy, Biome, TypeScript và build production đạt. |
| Dữ liệu | PASS | Khóa ngoại, trạng thái phiên, quyền và nạp lặp trên hai cấu hình PostgreSQL. Không thêm migration. |
| Hợp đồng | PASS | Kiểu web khớp OpenAPI. Kiểm tra cookie, cache và mã 200, 201, 204, 401, 403, 409, 422, 429, 503. |
| Nghiệp vụ | PASS | Đăng nhập tạo phiên mới. Đăng xuất chỉ thu hồi phiên hiện tại. |
| Giao diện | PASS | Chrome ở 360 và 1440 px, bàn phím, lỗi, thử lại và Quay lại. |
| Quyền | PASS | Khách, A, B và admin được kiểm tra tại API, kể cả khi quyền thay đổi trong DB. |
| Riêng tư | PASS | Không còn bản nháp, kết quả hay hồ sơ A trong T02. Kiểm tra dấu nhận diện thử trong log và phản hồi. |
| Đồng thời | PASS | Đăng ký trùng, hai tab, hai phiên độc lập và phản hồi muộn. |
| AI | N/A | M03 kiểm tra quyền và vòng đời dữ liệu trên trang. Dùng phản hồi mô phỏng, không gọi mô hình thật. |
| Hiệu năng | NOT RUN | Có thời lượng bộ thử cục bộ. Chưa đo tải production hoặc giới hạn đăng nhập trên nhiều tiến trình. |
| Phục hồi | PASS | Mất kết nối, DB dừng rồi khởi động, 503 và 401. Không tự gửi lại lệnh ghi. |
| Hồi quy | PASS | Lặp lại ca lỗi, luồng cũ, kiểm tra bộ thử và truy vết kế hoạch. |

**Tổng** · 11 PASS, 1 N/A, 1 NOT RUN. Chưa kiểm Firefox, Safari, điện thoại vật lý hoặc môi trường production. [T29](../../../IntentShop-Gemini/acceptance.csv) về giỏ, đơn và tư vấn vẫn NOT RUN tại M13, thuộc NT-13 và G09. Q01 toàn dự án chưa hoàn tất.

## Kết quả chạy và giới hạn

| Bộ kiểm tra | Kết quả |
|---|---|
| `npm --prefix apps/web run check` và `npm --prefix apps/web run build` | 55/55 bài web, lint, kiểu, OpenAPI và build production đạt. |
| Chrome 159 trên bản dựng cuối | 19/19 nhóm hồi quy tài khoản trong 66,769 giây, không có lỗi trang hoặc kết nối ngoài dự kiến. Các ca bổ sung ở T02, hai phiên độc lập và thu hồi trên hai tab cũng đạt. Không thấy dấu nhận diện thử trong log thu tại máy. |
| `apps/web/scripts/check-session-sync.mjs` | PASS · Tái hiện được lỗi mất bản nháp sau khi hiện tab ẩn trước lần sửa cuối. Chạy lại giữ nguyên bản nháp mới và không phát tín hiệu trùng. |
| `python -m unittest discover -s apps/api/tests -q` | 63/63. Ruff đạt. mypy đạt trên 16 tệp nguồn. |
| `python apps/api/tests/check_server.py` | Uvicorn CLI 6/6 và ứng dụng dựng sẵn 8/8. |
| `python infra/tests/check_postgres.py -q` | PostgreSQL 17.12 Alpine 30/30 trong 230,405 giây. Bật `REVIEW_PGVECTOR=1` với pgvector 1.0.0 trên PG17 Bookworm đạt 30/30 trong 205,438 giây. Hai lượt dùng cùng bộ ca, mỗi lượt có DB tạm riêng. |
| Hạ tầng và demo ngoại tuyến | 21/21 kiểm tra hạ tầng, 34/34 kiểm tra demo. Không dùng khóa hay gọi Gemini. |
| Kế hoạch và bằng chứng | `test_phase1.py` 25/25, `check.py`, `check_traceability.py`, `check_split.py self-test` và `git diff --check` đạt. T01 và T02 PASS, 32 ca chưa chạy. |

Để lặp lại lỗi P3-06 từ gốc repo, dùng Python trong môi trường ảo dự án và Docker đang chạy. Lệnh chỉ thao tác trên Compose thử.

```powershell
& .\IntentShop-Gemini\.venv\Scripts\python.exe -X utf8 -B infra/tests/check_postgres.py `
  DatabaseReview.test_be008_unicode_login_and_concurrent_registration `
  DatabaseReview.test_db010_identity_seed_is_idempotent_and_preserves_roles_and_sessions `
  DatabaseReview.test_db010_identity_seed_is_idempotent_and_preserves_roles_and_sessions
```

**Hoàn tác** · Không có migration mới. Nếu cần, khôi phục đồng bộ API và web theo mốc `d64152d` trên môi trường thử, giữ các ca tái hiện. Kiểm tra lại P3-01 đến P3-06 và T02 trước khi xét cổng vì phiên bản gốc có lỗi riêng tư.

**Đề xuất** · Các ca bắt buộc trong M03 đã đạt, không còn lỗi L0/L1 đã biết trong phạm vi thử. Đề nghị nghiệm thu bản sửa, xác nhận lại NT-03 rồi G03. Hai cổng giữ REVIEW cho tới khi người dùng nghiệm thu.
