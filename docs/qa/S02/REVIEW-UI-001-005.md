# Rà soát UI-001 đến UI-005

**DONE** · 2026-12-31 · Người dùng đã nghiệm thu bản sửa · Mốc trước sửa `4b5b9e5`.

Đã đối chiếu [năm thẻ giao diện](../../../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md#ui-001), [ARC-004](../../design/ARC-004.md) và [hợp đồng demo](../../../IntentShop-Gemini/openapi.json). Các biên bản gốc giữ kết quả tại thời điểm nghiệm thu. Tiến độ là 45/450 thẻ DONE vì năm thẻ đã được tính từ các lần nghiệm thu ban đầu, còn phiếu rà soát không tính vào 450 việc. QA-001, NT-02 và G02 chưa được nghiệm thu.

## Phát hiện và kiểm tra lại

| Thẻ | Mức | Tái hiện trước sửa | Kết quả sau sửa |
|---|---|---|---|
| [UI-001](UI-001.md) | L2 | Trong lúc chờ, ba liên kết trỏ đến vùng chưa tồn tại. Khi cửa sổ 320 px có thanh cuộn dọc, chiều rộng tối thiểu của thân trang vượt vùng hiển thị. | Trang chờ và trang chính đều có đủ đích. Enter ở liên kết bỏ qua điều hướng chuyển đến `main-content`. Thanh điều hướng tự xuống dòng, các liên kết chính cao tối thiểu 44 px. |
| [UI-002](UI-002.md) | L3 | Giá trị JSON `-0` hiển thị thành `-0 đ`. | Cả bốn bộ định dạng đều hiển thị như số 0. Giá thiếu và cân nặng thiếu vẫn hiện “Chưa rõ”. RAM 1024 GB giữ đơn vị GB, SSD 1024 GB thành 1 TB và SSD 1536 GB thành 1.536 GB. |
| [UI-003](UI-003.md) | L2 | Kiểu `Search` yêu cầu thêm năm trường có mặc định dù API nhận riêng `confirmed: true`. Đổi LF sang CRLF cũng làm báo sai lệch. | Đã sinh lại kiểu. Kiểm tra bản tối thiểu, trường hợp thiếu `confirmed` và trường hợp gửi `false`. CRLF đạt, thêm một dòng bị phát hiện, sinh lại khôi phục tệp. Bỏ bắt buộc `Question.text` vẫn làm phép thử TypeScript thất bại đúng dự kiến. |
| [UI-004](UI-004.md) | L1 | Gửi từ trang mặc định nhận HTML 404. API demo chạy khác cổng và chưa cho phép trình duyệt gọi khác nguồn. | Thêm [hai tuyến chuyển tiếp cục bộ](../../../apps/web/app/api/v1/ai/%5Boperation%5D/route.ts) dùng chung một trình xử lý. Chỉ bật khi đặt cổng đích. Cả phân tích và đề xuất đã chạy qua Next.js đến FastAPI. Trang chính chỉ gọi phân tích. Đề xuất được kiểm riêng qua lớp gọi API. |
| [UI-004](UI-004.md) | L2 | HTML 404 và lỗi 503 rỗng gây lỗi đọc JSON làm mất mã HTTP. Phản hồi 200 sai cấu trúc vẫn lọt qua lớp gọi API. | Giữ mã lỗi, kiểm dữ liệu trước khi trả về màn hình. Thử hủy trước khi gửi, khi đọc JSON, khi phản hồi hoặc lỗi mạng đến muộn. |
| [UI-005](UI-005.md) | L1 | Sửa câu khi yêu cầu cũ đang chờ có thể để kết quả cũ xuất hiện dưới câu mới. Gửi không có giới hạn chờ ở giao diện. | Thay nội dung hoặc rời trang sẽ hủy yêu cầu đang chờ. Hết 40 giây có thể thử lại. Đã kiểm bằng phản hồi trễ 6, 8 và 43 giây. |
| [UI-005](UI-005.md) | L2 | Thử lại xuất hiện cả ở lỗi cần sửa đầu vào. Trong lúc sửa, kiểm tra 422 bằng bàn phím phát hiện con trỏ rơi về thân trang. Giới hạn cũ đếm sai ký tự ngoài BMP. | 422 đưa con trỏ về ô nhập nếu còn ở trong biểu mẫu. Dùng một nút gửi cho cả Enter và Space. Chỉ cho thử lại với HTTP 429/503 khi máy chủ không từ chối, hoặc khi lỗi kết nối, quá hạn, kết quả không đọc được. Đếm theo điểm mã Unicode. |
| Kiểm tra web | L2 | Một lần cài sạch trên Windows vượt giới hạn 120 giây. | Riêng `npm ci` được phép chạy 300 giây mỗi lần và ưu tiên bộ nhớ đệm. Các bước khác giữ 120 giây. Kiểm tra trường hợp sai phiên bản và sai kiểu vẫn bắt buộc. |

## Bản ghi thao tác

Chạy [bản thử cục bộ](../../../infra/README.md#web-demo) bằng dữ liệu tổng hợp. Các ca trễ, lỗi cố định và đếm số lần gửi dùng máy chủ thử tạm thời. Khi thử mất kết nối và khôi phục, dừng hẳn máy chủ rồi chạy lại FastAPI gốc ở chế độ `local`.

| Thao tác | Quan sát |
|---|---|
| Đo trang chính ở 320, 360, 600, khoảng 602, 768 và 1280 px | Chiều rộng nội dung bằng chiều rộng khả dụng, lần lượt 305, 345, 585, 586, 753 và 1265 px. Hai thẻ giá và thông số xếp dọc đến 600 px, nằm cạnh nhau ở các cỡ lớn hơn đã thử. Đi được đến danh mục, hướng dẫn và đầu trang. |
| Dựng riêng `layout.tsx`, `loading.tsx` cùng CSS vì trang chính được dựng tĩnh | Ba thẻ chờ xếp một cột ở 320 và 360 px, ba cột ở 1280 px. Không tràn ngang. Cả năm liên kết đều có đích. |
| Enter gửi, Enter thử lại, Space thử lại | Máy chủ thử đếm đúng 3 lần, cùng độ dài dữ liệu. Hai lần 503, tiếp theo 200 và câu hỏi bổ sung ngân sách. |
| Gửi 422, 503 từ chối thử lại và 200 có trường sai kiểu | 422 yêu cầu chỉnh sửa. 503 với `retryable: false` không cho gửi lại cùng nội dung. Dữ liệu 200 hỏng báo lỗi dễ hiểu và trang vẫn hoạt động. Không hiển thị thông tin lỗi nội bộ đã cài vào dữ liệu thử. |
| Đổi câu khi đang chờ, gửi câu mới rồi đợi kết quả cũ | Kết quả mới được giữ. Khi tải lại trang trước phản hồi trễ, trang mới ở trạng thái rỗng. |
| Hai tab, một tab quá hạn và tab kia nhập ký tự ngoài BMP | Tab chờ hiện lỗi sau 40 giây rồi thử lại thành công. Tab kia gửi được đúng 600 ký tự. Với 601 ký tự, nội dung vẫn còn để sửa và nút gửi bị khóa. Toàn khoảng trắng cũng bị khóa. |
| Dừng dịch vụ, gửi bằng Enter, khởi động lại, nhấn Space | Nút vẫn được chọn, nội dung không mất. Nhận “Đã nhận nhu cầu.” và câu hỏi mức giá. Không có lỗi hoặc cảnh báo ở console trong lượt này. |
| Gọi đề xuất qua lớp gọi API của web và máy chủ Next.js | Chỉ xác nhận trả về 3 máy. Xác nhận sai trả 422. Với trần 20 triệu cho cả bộ, RAM 16 GB, GPU rời 6 GB, chuột và mục đích lập trình, nhận L02 và A01, tổng 19.780.000 đ, dư 220.000 đ. Trần bằng đúng tổng trả dư 0 đ với `lte`, loại L02 với `lt`. |

## Hồi quy tự động

Máy Windows chạy Node.js 24.18.0, npm 11.16.0 và Python 3.14.5 cho các bộ Python dưới đây. Mỗi ca chỉ tính một lần dù đã chạy lại.

| Bộ | Kết quả |
|---|---|
| [Web](../../../apps/web/tests) | 20/20 · 11 ca gọi API, 2 ca chuyển tiếp HTTP với máy chủ tạm, 2 ca hợp đồng và 5 ca định dạng |
| [Demo ngoại tuyến](../../../infra/tests/run_offline_api.py) | 34/34 |
| [API nền](../../../apps/api/tests) | 33/33 |
| [Hạ tầng](../../../infra/tests) | 12/12 |
| [Phase 1](../../../IntentShop-Gemini/test_phase1.py) | 17/17 |
| Tổng | **116/116** |

Kiểm tra riêng ngoài tổng trên gồm TypeScript, đồng bộ kiểu OpenAPI, bản dựng Next.js, Biome 2.3.15 trên 15 tệp, Ruff cho mã kiểm tra cài đặt và [hai lượt cài sạch](../../../infra/tests/check_web_lock.py). Biome ban đầu báo ba lỗi dùng phần tử HTML và bốn cảnh báo CSS. Đã dùng `output` cho trạng thái, bỏ nhóm lặp nhãn và chỉ bật chuyển động khi người dùng không yêu cầu giảm chuyển động. Trình duyệt nhận được cả hai vùng trạng thái sau khi sửa. Không thêm phụ thuộc vào dự án.

Mỗi lượt cài trong thư mục tạm chạy `npm ls --all`, kiểm kiểu và 20 ca web. Mã SHA-256 của lockfile giữ nguyên `7ff4c8201a70ef1efb7c04c6918fdd94bfe748e9104f80b1f9b768159cbae866`. Kiểm tra kế hoạch, đối chiếu Q01–Q10 và tự kiểm tra phân tách dữ liệu đều đạt.

## Đánh giá 13 chiều

| Chiều | Kết quả | Bằng chứng và giới hạn |
|---|---|---|
| 1 · Yêu cầu | PASS | Có kiểm tra trực tiếp cho tiêu chí của cả năm thẻ và điều hướng trên màn hẹp. |
| 2 · Mã nguồn | PASS | Kiểm kiểu, kiểm tra mã, dựng web, kiểm sai lệch kiểu và khóa phụ thuộc. |
| 3 · Dữ liệu | PASS | Thử số 0, thiếu dữ liệu, số ngoài phạm vi, đơn vị và độ dài Unicode. Không có thay đổi DB. |
| 4 · Hợp đồng | PASS | Thử API demo thật, xác nhận tối thiểu, HTTP lỗi, HTML thay JSON và dữ liệu lồng sai kiểu. |
| 5 · Nghiệp vụ | PASS | Kiểm tổng bộ, số dư và biên “dưới” với “tối đa” qua API mẫu. Giỏ và đơn thuộc các module sau. |
| 6 · Giao diện | PASS | Kiểm màn hình chờ riêng, trang chính, bàn phím, trạng thái lỗi và phục hồi. Chưa thử trình đọc màn hình chuyên dụng. |
| 7 · Quyền | PASS | Trong phạm vi demo, chỉ chấp nhận hai thao tác cục bộ đã cấu hình, đúng nguồn và JSON. Từ chối chuyển hướng. Quyền người dùng thuộc M03. |
| 8 · Riêng tư | PASS | Không chuyển tiếp cookie, thông tin xác thực và Set-Cookie. Thử thông báo lỗi với chuỗi nội bộ giả. Chỉ ghi dữ liệu thử vào biên bản. |
| 9 · Đồng thời | PASS | Hai tab độc lập, thay câu giữa chừng và thử lại từng lần. |
| 10 · AI | N/A | Năm thẻ không đánh giá mô hình. Demo xử lý cục bộ và hỏi lại khi thiếu ngân sách. Không gọi Gemini. |
| 11 · Hiệu năng | PASS | Trang chính có 106 kB JavaScript tải lần đầu theo Next.js. Hai lượt gọi bộ L02 và A01 qua web trên máy này mất 60 và 210 ms. Chưa đo tải sản xuất. |
| 12 · Phục hồi | PASS | Mất dịch vụ, khởi động lại, quá hạn, phản hồi muộn và lỗi dữ liệu đều có thao tác kiểm lại. |
| 13 · Hồi quy | PASS | 116 ca đạt. Đã cập nhật hướng dẫn chạy và liên kết về biên bản gốc. |

**Giới hạn** · Các ca tích hợp DB của QA-001, T01–T34 cho ứng dụng đầy đủ và dịch vụ AI bên ngoài đều **NOT RUN** trong đợt này. Giao diện chỉ gửi lại khi người dùng thao tác. Hai API demo chưa có quy định chờ theo header `Retry-After`. Cần kiểm riêng quy định này khi nối với API sản phẩm.

**Kết luận** · 12 PASS, 1 N/A trong phạm vi rà soát. Không còn lỗi L0/L1 đã tái hiện chưa xử lý. Người dùng đã nghiệm thu bản sửa giao diện ngày 2026-12-31.

**Hoàn tác** · Tắt chuyển tiếp bằng cách bỏ `INTENTSHOP_DEMO_PORT` và khởi động lại web. Để hoàn tác toàn bộ, đối chiếu mốc `4b5b9e5`, hoàn tác riêng thay đổi giao diện, kiểm thử và tài liệu đợt này rồi dựng lại web. Không cần khôi phục DB.
