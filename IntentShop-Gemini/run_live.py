"""Check both Gemini APIs against the demo, then serve the same app instance."""
import argparse
import sys
import threading
import webbrowser
from getpass import getpass
from time import monotonic
from typing import Literal, TypedDict

import provider
import uvicorn
from app import Question, Search, app, parse, recommend

DEMO = "Tôi cần laptop lập trình, RAM tối thiểu 16 GB, GPU rời VRAM ít nhất 6 GB. Tối đa 20 triệu đồng cho cả máy và chuột."


class ExpectedSearch(TypedDict):
    amount_vnd: int
    budget_op: Literal["lt", "lte", "none"]
    budget_scope: Literal["laptop", "basket"]
    ram_gb: int
    vram_gb: int
    mouse: bool
    discrete: bool
    exclude_discrete: bool


def verify_live():
    if not provider.enabled():
        raise RuntimeError("MISSING_KEY")
    start = monotonic()
    result = parse(Question(text=DEMO))
    if result["mode"] != "gemini" or result["warning"]:
        raise RuntimeError("generateContent · " + (result["warning"] or "NO_LIVE_RESULT"))
    intent = result["intent"]
    print(f"generateContent · {provider.TEXT_MODEL} · {monotonic()-start:.2f}s · đã nhận JSON.")
    expected: ExpectedSearch = {
        "amount_vnd": 20000000,
        "budget_op": "lte",
        "budget_scope": "basket",
        "ram_gb": 16,
        "vram_gb": 6,
        "mouse": True,
        "discrete": True,
        "exclude_discrete": False,
    }
    wrong = [k for k,v in expected.items() if intent.get(k)!=v]
    if not intent["purposes"]:
        wrong.append("purposes")
    if intent["weight_g"] is not None:
        wrong.append("weight_g")
    # Fresh vectors rather than relying on a previous test. No customer data.
    provider.catalog_vectors.cache_clear()
    start = monotonic()
    search = Search(confirmed=True, **expected, purposes=["lập trình"] if wrong else intent["purposes"])
    rows = recommend(search)
    if rows["mode"] != "hybrid" or rows["warning"]:
        raise RuntimeError("batchEmbedContents · " + (rows["warning"] or "NO_LIVE_RESULT"))
    print(f"batchEmbedContents · {provider.VECTOR_MODEL} · {monotonic()-start:.2f}s · đã nhận vector.")
    if wrong:
        raise RuntimeError("Hai API có phản hồi nhưng AI hiểu sai các trường " + ", ".join(wrong))
    if [(r["sku"], (r["mouse"] or {}).get("sku"), r["total_vnd"]) for r in rows["items"]] != [("L02","A01",19780000)]:
        raise RuntimeError("Kết quả khác bộ mẫu L02 + A01. Kiểm tra lại catalog.csv.")
    print("ĐẠT · Hai API đã trả dữ liệu. Bộ L02 + A01 đúng 19.780.000 đồng.")


def main():
    parser = argparse.ArgumentParser(description="Thử hai API thật với dữ liệu mẫu IntentShop.")
    parser.add_argument("--check-only",action="store_true",help="Chỉ thử kết nối, không mở web")
    parser.add_argument("--port",type=int,default=8000)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Chọn cổng từ 1024 đến 65535.")
    print("IntentShop · Kiểm tra Gemini thật bằng 1 yêu cầu generateContent và tối đa 2 yêu cầu batchEmbedContents.")
    print("Muốn dùng miễn phí, chỉ nhập khóa thuộc dự án Free Tier. Ứng dụng không xác minh gói cước. Không nhập thông tin cá nhân.")
    if input("Nhập GO để tiếp tục hoặc Enter để dừng: ").strip().upper() != "GO":
        print("Đã dừng trước khi kết nối.")
        return 0
    if not provider.KEY:
        if not sys.stdin.isatty():
            print("Không có cửa sổ nhập khóa ẩn. Hãy chạy trong terminal riêng của bạn.")
            return 2
        provider.KEY = getpass("Nhập Gemini API key từ Google AI Studio (ẩn, chỉ giữ trong phiên này): ").strip()
    provider.MODE="gemini"
    try:
        verify_live()
    except RuntimeError as e:
        print("CHƯA ĐẠT ·",e)
        print("Xem bảng xử lý lỗi trong README.md. Không chuyển sang kết quả giả lập.")
        return 1
    if not args.check_only:
        address=f"http://127.0.0.1:{args.port}/"
        print("Mở",address,"· Ctrl+C để dừng.")
        # Browser opens only after this server has bound to the local port.
        class LocalServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets)
                if self.started:
                    threading.Thread(target=webbrowser.open, args=(address,),daemon=True).start()
        LocalServer(uvicorn.Config(app, host="127.0.0.1", port=args.port, access_log=False)).run()
    return 0


if __name__=="__main__":
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (KeyboardInterrupt,EOFError):
        print("\nĐã dừng.")
        sys.exit(130)
