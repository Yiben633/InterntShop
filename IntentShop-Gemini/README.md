# IntentShop V3 · API hiểu nhu cầu và tìm laptop

Gói có một bản demo chạy trên máy cá nhân và kế hoạch 450 thẻ cho ứng dụng đầy đủ. Demo có trang nhập tiếng Việt, form sửa điều kiện, API phân tích nhu cầu và API gợi ý tối đa ba máy. Tất cả 12 mã hàng là dữ liệu tổng hợp, có 6 laptop đang bán và còn hàng. Không tạo tài khoản, đơn hay thanh toán trong demo.

**Cấu hình đi kèm** · `gemini-3.1-flash-lite` trích xuất điều kiện, `gemini-embedding-2` lập vector tìm kiếm. Trình duyệt chỉ nói chuyện với máy chủ FastAPI trên máy cá nhân.

### Chạy Gemini trên Windows

1. Vào [Google AI Studio](https://aistudio.google.com/apikey) và tạo một khóa Gemini trong dự án **Free Tier**. Kiểm tra lại gói và [hạn mức](https://aistudio.google.com/rate-limit) trước khi dùng. Ứng dụng không đọc được thông tin thanh toán. Nếu dự án đã bật trả phí, yêu cầu có thể bị tính tiền. Chỉ dùng câu hỏi và sản phẩm giả lập. Dữ liệu trên gói miễn phí có thể được Google sử dụng để cải thiện sản phẩm.
2. Giải nén vào thư mục mới. Dùng khóa Gemini cho cả hai mô hình. Không sao chép cấu hình hoặc vector từ V2. Dữ liệu sản phẩm mẫu và thứ tự thẻ vẫn giữ nguyên.
3. Chạy trình kiểm tra dưới đây. Lần khởi động kiểm tra bằng một câu mẫu, một lô mô tả sản phẩm và một truy vấn tìm kiếm. Thử thành công sẽ mở trình duyệt tại địa chỉ cục bộ.

Mở `START-GEMINI.cmd` trên máy có Python 3.12 và trình khởi chạy `py`. Chương trình tạo `.venv` nếu thiếu và đồng bộ các phiên bản trong `requirements.txt` mỗi lần mở. Đọc số lượt gọi và chỉ gõ `GO` nếu đồng ý sử dụng tài khoản API của mình. Khi chưa có khóa trong môi trường hoặc `.env`, nhập khóa ở dấu nhắc ẩn trên máy. Không cần gửi khóa trong chat. Chương trình không ghi khóa nhập tay ra file.

Khi mô hình trả đúng điều kiện chuẩn và tìm ra L02 + A01, chương trình mở ứng dụng với hai API đã bật. Nếu không đạt, nó báo lỗi và dừng. Khi ứng dụng đang chạy, yêu cầu mới có thể phát sinh phí. Dừng bằng Ctrl+C. Lệnh này ưu tiên dùng Gemini cho riêng phiên đó, kể cả khi chế độ mặc định là local.

Trên macOS hoặc Linux, sau khi cài thư viện theo hướng dẫn, chạy `.venv/bin/python run_live.py`. Thêm `--check-only` để chỉ kiểm tra, hoặc `--port 8001` khi cổng mặc định đã có người dùng. Nếu chỉ cần thử logic không phát sinh phí, dùng lệnh Uvicorn với chế độ local ở mục 1.

## 1. Chạy thủ công trên Windows hoặc macOS/Linux

Giải nén toàn bộ. Tại thư mục chứa `app.py`, mở PowerShell. Hướng dẫn này dùng Python 3.12. Đợt rà soát Phase 1 chạy kiểm thử ngoại tuyến trên Python 3.14. Cần mạng khi cài thư viện.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
~~~

Mở [trang thử IntentShop](http://127.0.0.1:8000/) hoặc [tài liệu API](http://127.0.0.1:8000/docs). Bấm **Phân tích nhu cầu**, rà lại điều kiện rồi bấm **Xác nhận và tìm**. Nhấn Ctrl+C trong cửa sổ máy chủ để dừng. Lần sau chỉ cần lệnh cuối. Nếu cổng bận, đổi 8000 thành 8001 trong lệnh và địa chỉ.

Trên macOS hoặc Linux, thay bằng các lệnh sau.

~~~bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000
~~~

## 2. Cấu hình Gemini lâu dài, tùy chọn

Khi chưa có tệp .env hoặc biến cấu hình, `local` dùng quy tắc giới hạn và từ khóa. Đây là cách thử luồng trước khi có API key. Chỉ thực hiện các bước sau khi bạn muốn gửi truy vấn ra dịch vụ bên ngoài.

1. Dừng máy chủ. Kiểm tra gói dự án trong [Google AI Studio](https://aistudio.google.com/apikey). Chỉ dùng dự án Free Tier để tránh phí.
2. Sao chép `.env.example` thành `.env` cạnh `provider.py`, không ghi đè nếu đã có. Trong PowerShell dùng `Copy-Item .env.example .env` khi chưa có tệp. Mở bằng trình soạn thảo trên máy. Giữ `INTENTSHOP_AI_MODE=gemini` và điền khóa vào dòng `GEMINI_API_KEY=`. Tránh tên tệp `.env.txt`. Biến môi trường đã đặt trong shell có ưu tiên.
3. Giữ cấu hình mẫu hoặc chọn ID mô hình bạn có quyền dùng, tương thích với generateContent có hỗ trợ JSON Schema và Embeddings tương ứng. Khởi động lại server. Không gửi khóa vào chat, đưa vào HTML, log, ảnh chụp hay commit tệp `.env`.
4. Thử câu có sẵn. Kết quả phân tích phải mang nhãn **Gemini**. Giữ một mục đích như “lập trình” để kiểm tra bước tìm. Kết quả phải mang nhãn **Từ khóa và ngữ nghĩa**. Chỉ dòng báo chế độ khi mở trang chưa chứng minh khóa hoạt động.
5. Khi xong, đặt lại `INTENTSHOP_AI_MODE=local` và khởi động lại. Chỉ chạy ở 127.0.0.1. Demo chưa có đăng nhập, hạn mức theo người dùng hay bảo vệ chi phí cho máy chủ công khai.

Khi bật AI, mỗi lần bấm phân tích gửi câu nhập đến generateContent qua header xác thực của backend. Khi tìm có mục đích và có ứng viên, server gửi danh sách mục đích đã xác nhận đến Embeddings API. Lần đầu gửi thêm một lô mô tả laptop mẫu, lưu vector sản phẩm trong bộ nhớ đến khi khởi động lại. Không nhập thông tin cá nhân. Không tự thử lại khi lỗi. Không đưa cookie hay dữ liệu giao nhận vào yêu cầu. Thay đổi CSV cần khởi động lại server.

| Dấu hiệu | Cách xử lý |
|---|---|
| MISSING_KEY | Kiểm tra biến môi trường, thư mục và tên tệp .env rồi khởi động lại |
| UPSTREAM_400, 401, 403, 404 | Kiểm tra khóa, quyền dự án, định dạng yêu cầu và ID mô hình. Nếu vừa tạo khóa, chờ một phút rồi thử lại. Không in khóa |
| INVALID_MODEL_ID, INVALID_KEY_FORMAT | Kiểm tra tên mô hình và bỏ khoảng trắng trong khóa. | 
| UPSTREAM_429 | Kiểm tra hạn mức và ngân sách, dùng local trong lúc chờ |
| TIMEOUT hoặc CONNECTION_OR_PAYLOAD | Kiểm tra kết nối đến dịch vụ. Dùng biểu mẫu nếu đang gián đoạn |
| INVALID_OR_UNGROUNDED, REFUSAL, INCOMPLETE | Không dùng kết quả lỗi. Kiểm tra điều kiện đã nhận và sửa bằng tay |
| VECTOR_DIMENSION hoặc INVALID_EMBEDDING | Kiểm tra mô hình, khởi động lại. Kết quả tạm thời dùng từ khóa |
| Bộ lọc | Không có mục đích cần nhúng hoặc không có ứng viên. Không phát sinh yêu cầu embedding |

## 3. Tự kiểm tra

Trong kho IntentShop, `check.py` ưu tiên kế hoạch chính tại `../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md`. Nếu thiếu tệp này khi dùng demo độc lập, lệnh đọc bản mẫu cạnh script. Dòng đầu của kết quả cho biết tệp đã chọn. Lệnh báo lỗi nếu bộ đếm đầu tệp lệch số thẻ DONE. Các tệp CSV luôn được đọc từ thư mục demo.

Để chỉ kiểm tra kế hoạch và dữ liệu mẫu từ gốc kho trên Windows, chạy `py -B IntentShop-Gemini/check.py`. Lệnh này dùng thư viện chuẩn của Python.

Sau khi cài, chạy trong PowerShell tại thư mục giải nén.

~~~powershell
.\.venv\Scripts\python.exe check.py
.\.venv\Scripts\python.exe -m unittest -v test_api
~~~

Trên macOS hoặc Linux thay đường dẫn Python bằng `.venv/bin/python`. Lệnh đầu kiểm cấu trúc 450 thẻ và dữ liệu mẫu. Lệnh sau chạy bộ kiểm thử ngoại tuyến trong `test_api.py`. Phản hồi giả chỉ dùng trong bộ kiểm thử. Tệp `acceptance.csv` chứa 34 ca độc lập của đồ án đầy đủ, ban đầu đều NOT RUN. Khi chạy AI thật, ghi phiên bản, mã ca, kết quả và lỗi đã lược dữ liệu riêng.

Trong kho đầy đủ, dùng `.\.venv\Scripts\python.exe -B ../infra/tests/run_offline_api.py` từ `IntentShop-Gemini` để kiểm tra API với khóa rỗng, tắt đọc `.env` và chặn kết nối ngoài qua socket Python. Chạy thêm các lệnh sau từ cùng thư mục để đối chiếu kế hoạch, thiết kế, phiếu nghiệm thu và dữ liệu. Các lệnh này không gọi Gemini hay cập nhật trạng thái trong `acceptance.csv`.

~~~powershell
.\.venv\Scripts\python.exe -B check_traceability.py
.\.venv\Scripts\python.exe -B check_split.py self-test
.\.venv\Scripts\python.exe -B -m unittest -q test_phase1
~~~

- Thử trần 20.000.000 đồng với RAM 16 GB, GPU rời 6 GB và chuột. Mong đợi L02 + A01 giá 19.780.000 đồng.
- Sửa trần cả bộ thành 19.700.000 đồng. Mong đợi rỗng. Với trần bằng 19.780.000 đồng, chọn “Tối đa” thì đạt, “Dưới” thì không.
- Nhập “khoảng 20 triệu”. Phải chọn cách hiểu giá trước khi tiếp tục. Nếu chọn không giới hạn thì không áp trần.
- Thử “Không cần GPU rời” rồi “Không chấp nhận GPU rời”. Trường GPU lần lượt hiển thị “Không bắt buộc” và “Loại trừ”. Khi gọi API tìm, dùng `exclude_discrete=true` để loại GPU rời. Bật đồng thời `discrete` và `exclude_discrete` trả 422.
- Gửi `confirmed` bằng giá trị JSON `true`. Nếu có trần và kèm chuột, cần chọn `budget_scope` là `basket` hoặc `laptop`. [Hợp đồng ARC-004](../docs/design/ARC-004.md) mô tả các trường và lỗi.

## 4. Mở rộng vào đồ án

Mở [kế hoạch chính trong Videcode](../Videcode/IntentShop-VibeCoding-Master-Plan-V3.md) (bản cạnh script là mẫu đóng gói), đọc mục V3 ở đầu file. `openapi.json` mô tả ba API của demo, có thể nhập vào Postman. `app.py` quản lý lọc và xếp hạng, `provider.py` giao tiếp Gemini, `index.html` là giao diện tối thiểu. Dữ liệu đọc từ `catalog.csv`. Bản demo dùng RAM, VRAM tối thiểu, trần giá, trọng lượng tối đa, GPU rời và một chuột tùy chọn. Các yêu cầu ngoài phạm vi, ví dụ hãng, pin, khoảng giá hai đầu hoặc hội thoại nhiều lượt, cần triển khai theo kế hoạch. Kiểm tra các trường đã hiểu trước khi xác nhận.

Tài liệu Google gồm [khóa API](https://ai.google.dev/gemini-api/docs/api-key), [generateContent](https://ai.google.dev/api/generate-content), [Embeddings](https://ai.google.dev/gemini-api/docs/embeddings) và [bảng giá](https://ai.google.dev/gemini-api/docs/pricing).
