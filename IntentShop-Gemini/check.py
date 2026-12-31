"""Kiểm cấu trúc kế hoạch và các giả định của bộ mẫu. Chạy ngoại tuyến, chỉ đọc."""
import csv
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUNDLED_PLAN = ROOT / "IntentShop-VibeCoding-Master-Plan-V3.md"
WORKSPACE_PLAN = ROOT.parent / "Videcode" / BUNDLED_PLAN.name
PLAN = WORKSPACE_PLAN if WORKSPACE_PLAN.is_file() else BUNDLED_PLAN
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

def require(ok, message):
    if not ok:
        raise SystemExit("LỖI · " + message)

def rows(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def gate_status(doc, code):
    """Read the gate itself. A dependency or a past decision is not a current GO."""
    section = re.search(rf"^### {re.escape(code)} · .*?\n(.*?)(?=^## |\Z|^### )", doc, re.M | re.S)
    if not section:
        return "TODO"
    status = re.search(
        r"^(?:\*\*Trạng thái cổng\*\* · )?(?:\*\*)?(GO|NO-GO|REVIEW|BLOCKED)\b",
        section[1],
        re.M,
    )
    return status[1] if status else "TODO"

def plan_check():
    print("Kế hoạch đang đọc ·", PLAN.parent.name + "/" + PLAN.name)
    doc = PLAN.read_text(encoding="utf-8")
    cards = re.findall(r"^#### ([A-Z]+-\d{3}) · (.+)\n\n\*\*([A-Z_]+)\*\* · (M\d\d) · (.+)$", doc, re.M)
    require(len(cards) == len({c[0] for c in cards}) == 450, "Số lượng hoặc mã thẻ sai")
    for prefix, count in (("NT-", 16), ("G", 12)):
        gates = re.findall(rf"^### ({prefix}\d\d) ·", doc, re.M)
        require(gates == [f"{prefix}{n:02}" for n in range(1, count+1)],
                f"Số, mã hoặc thứ tự phiếu {prefix} sai")
    blocks = re.split(r"^#### [A-Z]+-\d{3} · ", doc, flags=re.M)[1:]
    for (code, _, status, _, _), block in zip(cards, blocks):
        if status == "DONE":
            checklist = re.findall(r"^- \[(.)\] (.+)$", block.split("\n### ")[0], re.M)
            require(len(checklist) >= 3 and all(mark.lower() == "x" for mark, _ in checklist)
                    and all(any(text.startswith(label) for _, text in checklist)
                            for label in ("**Đạt khi**", "**Hồi quy**")),
                    f"{code} DONE nhưng checklist chưa đủ")
    for a,b in zip(cards,cards[1:]):
        require(a[0]+" DONE" in b[4], "Kiểm tra phụ thuộc của " + b[0])
        if a[3] != b[3]:
            require("NT-"+a[3][1:]+" GO" in b[4], "Thiếu phiếu trước "+b[0])
    found = Counter(c[2] for c in cards)
    header = re.search(r"^\*\*(\d+)/450 DONE\b", doc, re.M)
    require(header is not None, "Thiếu bộ đếm tiến độ ở đầu kế hoạch")
    require(int(header[1]) == found["DONE"],
            f"Bộ đếm ghi {header[1]} nhưng có {found['DONE']} thẻ DONE")
    print("Kế hoạch · 450 mã duy nhất, 16 phiếu module, 12 phiếu giai đoạn.")
    print("Tiến độ theo thẻ ·",found["DONE"],"/ 450 DONE")
    for code,title,status,mod,dep in cards:
        if status != "DONE":
            print("Thẻ đầu chưa xong ·",mod,code,title,"—",status)
            print(dep,"· Đối chiếu biên bản và phiếu GO thủ công trước khi làm.")
            for gate in re.findall(r"(NT-\d\d|G\d\d) GO", dep):
                print("Trạng thái hiện tại ·", gate, gate_status(doc, gate))
            break
    else:
        print("Kiểm tra lại phiếu NT-16 và G12.")
    return cards

def data_check():
    raw = rows("catalog.csv")
    items = {r["sku"]:r for r in raw}
    require(len(items)==len(raw)==12, "Bộ nhỏ cần 12 SKU duy nhất")
    require(all(r.get("source") == "synthetic" for r in raw),
            "Mọi hàng phải có source=synthetic hoặc bị loại khỏi tập thử")
    require(sum(int(r["stock"]) for r in raw)==29,"T03 tổng tồn sai")
    require(all(int(r["stock"])>=0 and int(r["price_vnd"])>0 for r in raw),"Giá hoặc tồn sai")
    offered = [r for r in raw if r["active"]=="1" and int(r["stock"])>0]
    laptops = [r for r in offered if r["category"]=="laptop"]
    def price(r):
        return int(r["price_vnd"])
    def sku(rs):
        return sorted(r["sku"] for r in rs)
    require(sku(r for r in laptops if price(r)<20000000)==["L01","L02","L06","L08"],"T04 biên dưới")
    require(sku(r for r in laptops if price(r)<=20000000)==["L01","L02","L03","L06","L08"],"T05 biên bằng")
    require(sku(r for r in laptops if int(r["ram_gb"])>=16 and r["weight_g"] and int(r["weight_g"])<=1500)==["L01"],"T11 khối lượng")
    gpu = [r for r in laptops if r["gpu_type"]=="discrete" and int(r["vram_gb"])>=6]
    require(sku(r for r in gpu if price(r)<=20000000)==["L02"],"T12 VRAM")
    require(sku(r for r in laptops if price(r)<=20000000 and int(r["ram_gb"])>=32)==["L03"],"T14 RAM")
    require(not any(int(r["ram_gb"])>=64 for r in laptops),"T16 vô nghiệm")
    pairs=sorted((price(r)+price(a),r["sku"],a["sku"]) for r in gpu if int(r["ram_gb"])>=16
                 for a in offered if a["category"]=="mouse" and a["requires_port"] in r["ports"].split("+"))
    require([p for p in pairs if p[0]<=20000000]==[(19780000,"L02","A01")],"T17 bộ máy và chuột")
    require(pairs[0][0]-19700000==80000,"T18 chênh lệch")
    require(pairs[0][0]+price(items["A03"])==20130000,"T19 giỏ có sẵn")
    cases = rows("acceptance.csv")
    require([r["case_id"] for r in cases]==[f"T{i:02}" for i in range(1,35)],"Danh sách ca thử sai")
    print("Dữ liệu · 12 SKU, tồn 29, 34 ca được liệt kê. Bộ L02 + A01 đúng 19.780.000 đồng.")
    print("Nguồn ·",sum(r.get("source")=="synthetic" for r in raw),"/ 12 dòng có nhãn source=synthetic.")
    counts = Counter(row["status"] for row in cases)
    print("Sổ T01–T34 (chỉ đọc) ·", ", ".join(f"{n} {status}" for status, n in sorted(counts.items())))

if __name__=="__main__":
    plan_check()
    data_check()
