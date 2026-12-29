"""IntentShop local API slice. Local, stateless, no purchases."""
import csv
import re
import unicodedata
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

import provider

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="IntentShop · Trợ lý Gemini", version="3.0.0", redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
with (ROOT / "catalog.csv").open(encoding="utf-8-sig", newline="") as f:
    CATALOG = list(csv.DictReader(f))
for row in CATALOG:
    for column in ("price_vnd", "stock", "ram_gb", "ssd_gb", "vram_gb", "weight_g"):
        row[column] = int(row[column]) if row[column] else None
AVAILABLE = [r for r in CATALOG if r["active"] == "1" and r["stock"] > 0]
MACHINES = [r for r in AVAILABLE if r["category"] == "laptop"]
MICE = [r for r in AVAILABLE if r["category"] == "mouse"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class ErrorDetail(Strict):
    code: str
    message: str
    fields: list[list[str | int]]
    request_id: str
    retryable: Literal[False]


class ErrorEnvelope(Strict):
    error: ErrorDetail


class Question(Strict):
    text: str = Field(min_length=1, max_length=600, examples=[
        "Laptop lập trình, RAM 16 GB, GPU rời 6 GB, tối đa 20 triệu cả máy và chuột."
    ])


class Intent(Strict):
    amount_vnd: int | None
    budget_op: Literal["lt", "lte", "approx", "none"]
    budget_scope: Literal["laptop", "basket", "unknown"]
    ram_gb: int | None
    vram_gb: int | None
    weight_g: int | None
    discrete: bool
    mouse: bool
    purposes: list[str]
    evidence: list[str]
    clarification: str | None

    @model_validator(mode="after")
    def check_fields(self):
        if (self.amount_vnd is None) != (self.budget_op == "none"):
            raise ValueError("Ngân sách và toán tử chưa khớp.")
        for number, high in [(self.amount_vnd, 10**10), (self.ram_gb, 4096),
                             (self.vram_gb, 1024), (self.weight_g, 30000)]:
            if number is not None and not 0 < number <= high:
                raise ValueError("Số ngoài phạm vi.")
        if len(self.purposes) > 8 or any(not p or len(p)>80 for p in self.purposes):
            raise ValueError("Mục đích chưa hợp lệ.")
        return self


class Search(Strict):
    confirmed: Literal[True]
    amount_vnd: int | None = Field(default=None, gt=0, le=10**10)
    budget_op: Literal["lt", "lte", "none"] = "none"
    budget_scope: Literal["laptop", "basket"] = "basket"
    ram_gb: int | None = Field(default=None, ge=1, le=4096)
    vram_gb: int | None = Field(default=None, ge=1, le=1024)
    weight_g: int | None = Field(default=None, ge=1, le=30000)
    discrete: bool = False
    mouse: bool = False
    purposes: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_selection(self):
        if (self.amount_vnd is None) != (self.budget_op == "none"):
            raise ValueError("Chọn trần hoặc bỏ giới hạn.")
        if any(not p or len(p)>80 for p in self.purposes):
            raise ValueError("Mục đích quá dài.")
        return self


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": {
        "code": "CHECK_INPUT", "message": "Kiểm tra số tiền, đơn vị và các trường đã chọn.",
        "fields": [list(e["loc"]) for e in exc.errors()], "request_id": uuid.uuid4().hex,
        "retryable": False}})


def clean(text):
    t = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def money(text):
    pattern = r"(?<![\d.,])(\d{1,3}(?:[. ]\d{3}){2,3}|\d+(?:[.,]\d+)?)\s*(trieu|tr|k|vnd|dong|d)\b"
    for m in re.finditer(pattern, text):
        value, unit = m.groups()
        mult = {"tr": 1000000, "trieu": 1000000, "k": 1000}.get(unit, 1)
        value = value.replace(" ", "")
        if value.count(".") >= 2:
            value = value.replace(".", "")
        if len(value) > 16:
            continue
        amount = Decimal(value.replace(",", ".")) * mult
        if 0 < amount <= 10**10 and int(amount) == amount:
            yield int(amount), m.start()


def local_parse(original):
    text = clean(original)
    amounts = list(money(text))
    amount, op = None, "none"
    if len(amounts) == 1:
        amount, pos = amounts[0]
        before = text[:pos].rstrip()
        if before.endswith(("duoi", "it hon", "<")):
            op = "lt"
        elif before.endswith(("toi da", "khong qua", "khong vuot", "<=", "tran")):
            op = "lte"
        else:
            op = "approx"

    def size(label, maximum):
        match = re.search(r"\b(?:" + label + r")\b\s*(?:(?:toi thieu|tu|it nhat|>=)\s*)?(\d{1,4})\s*(?:gb|g)\b", text)
        if match and 0 < int(match[1]) <= maximum:
            return int(match[1])
        return None
    ram = size("ram", 4096)
    vram = size("vram|gpu roi|gpu", 1024)
    weight = re.search(r"(?:toi da|khong qua|<=)\s*(\d{1,5}(?:[.,]\d{1,3})?)\s*(kg|g)\b",text)
    grams = int(Decimal(weight[1].replace(",", ".")) * (1000 if weight[2]=="kg" else 1)) if weight else None
    if grams is not None and not 0 < grams <= 30000:
        grams = None
    mouse = "chuot" in text and not re.search(r"khong (?:can |lay )?chuot",text)
    discrete = "gpu roi" in text and not re.search(r"khong (?:can |lay )?gpu roi",text)
    scope = "basket" if any(k in text for k in ("ca bo","ca may va chuot","tong cong","tong ngan sach")) else "laptop" if "rieng may" in text else "unknown"
    purposes = [p for p in ("lập trình","học AI","chơi game","văn phòng","đồ họa","đa nhiệm")
                if clean(p) in text]
    return Intent(amount_vnd=amount, budget_op=op, budget_scope=scope, ram_gb=ram,
                  vram_gb=vram, weight_g=grams, discrete=discrete, mouse=mouse,
                  purposes=purposes, evidence=[], clarification=None)


def verify(intent, text):
    source = clean(text)
    if any(not phrase or phrase not in text for phrase in intent.evidence):
        raise ValueError("evidence")
    if intent.amount_vnd is not None and intent.amount_vnd not in [n for n,_ in money(source)]:
        raise ValueError("amount")
    for n in (intent.ram_gb, intent.vram_gb):
        if n is not None and not re.search(rf"(?<![\d.,]){n}\s*(?:gb|g)\b", source):
            raise ValueError("capacity")
    if intent.weight_g is not None:
        weights = [Decimal(s.replace(",", "."))*(1000 if u=="kg" else 1)
                   for s,u in re.findall(r"(\d+(?:[.,]\d+)?)\s*(kg|g)\b",source)]
        if intent.weight_g not in weights:
            raise ValueError("weight")
    base = local_parse(text)
    if base.amount_vnd and (intent.amount_vnd != base.amount_vnd or
            (base.budget_op != "approx" and intent.budget_op != base.budget_op)):
        raise ValueError("budget")
    if re.search(r"\b(khoang|tam|uoc chung)\s+\d",source) and intent.budget_op in ("lt","lte"):
        raise ValueError("approx")
    return intent


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(ROOT/"index.html")


@app.get("/api/v1/health/ready")
def ready():
    return {"catalog": "synthetic", "available_laptops": len(MACHINES),
            "mode": "gemini" if provider.enabled() else "local",
            "config_warning": "MISSING_KEY" if provider.MODE == "gemini" and not provider.KEY else None,
            "provider_checked": False}


@app.post("/api/v1/ai/intent", responses={
    422: {"model": ErrorEnvelope, "description": "Input không hợp lệ."}
})
def parse(data: Question):
    mode, warning = "local", None
    parsed = local_parse(data.text)
    if provider.enabled():
        try:
            raw = provider.extract(data.text, Intent.model_json_schema())
            parsed = verify(Intent.model_validate_json(raw), data.text)
            mode = "gemini"
        except provider.Unavailable as exc:
            warning = str(exc)
        except (ValidationError, ValueError):
            warning = "INVALID_OR_UNGROUNDED"
    elif provider.MODE == "gemini":
        warning = "MISSING_KEY"
    question = parsed.clarification
    if parsed.budget_op == "approx":
        question = "Đây là số tiền ước lượng. Bạn muốn đặt mức trần nào hay tìm không giới hạn?"
    elif parsed.mouse and parsed.budget_scope == "unknown" and parsed.amount_vnd:
        question = "Ngân sách này gồm cả chuột hay chỉ áp dụng cho laptop?"
    elif not parsed.amount_vnd:
        question = question or "Bạn muốn đặt mức giá tối đa hay tìm không giới hạn?"
    return {"mode": mode, "warning": warning, "intent": parsed.model_dump(),
            "question": question, "requires_confirmation": True}
def describe(r):
    gpu = ("GPU rời " + str(r["vram_gb"]) + " GB VRAM") if r["gpu_type"]=="discrete" else "đồ họa tích hợp"
    weight = str(r["weight_g"])+" g" if r["weight_g"] else "chưa rõ khối lượng"
    return f'{r["name"]}, laptop RAM {r["ram_gb"]} GB, SSD {r["ssd_gb"]} GB, {gpu}, {weight}, ' + r["tags"].replace("_"," ").replace("+",", ")


def candidate(r, filters):
    if filters.ram_gb and r["ram_gb"] < filters.ram_gb:
        return None
    if filters.vram_gb and r["vram_gb"] < filters.vram_gb:
        return None
    if filters.discrete and r["gpu_type"]!="discrete":
        return None
    if filters.weight_g and (r["weight_g"] is None or r["weight_g"]>filters.weight_g):
        return None
    mouse = None
    if filters.mouse:
        options = [a for a in MICE if a["requires_port"] in r["ports"].split("+")]
        if not options:
            return None
        mouse = min(options, key=lambda a: (a["price_vnd"],a["sku"]))
    total = r["price_vnd"] + (mouse["price_vnd"] if mouse else 0)
    check = total if filters.budget_scope=="basket" else r["price_vnd"]
    if filters.amount_vnd and (check > filters.amount_vnd or
            (check == filters.amount_vnd and filters.budget_op=="lt")):
        return None
    facts = [f'RAM {r["ram_gb"]} GB', f'SSD {r["ssd_gb"]} GB',
             f'GPU rời {r["vram_gb"]} GB VRAM' if r["gpu_type"]=="discrete" else "GPU tích hợp",
             f'{r["weight_g"]} g' if r["weight_g"] else "Chưa rõ cân nặng"]
    if mouse:
        facts.append(f'Chuột {mouse["sku"]} dùng cổng {mouse["requires_port"]} có trên máy')
    return {"sku": r["sku"], "name": r["name"], "price_vnd": r["price_vnd"],
            "mouse": None if not mouse else {k:mouse[k] for k in ("name","sku","price_vnd")},
            "total_vnd":total, "budget_left_vnd":filters.amount_vnd-check if filters.amount_vnd else None,
            "facts":facts}


def tokens(s):
    return set(re.findall(r"[a-z0-9]+",clean(s)))


@app.post("/api/v1/ai/recommendations", responses={
    422: {"model": ErrorEnvelope, "description": "Input không hợp lệ."}
})
def recommend(data: Search):
    matches = {r["sku"]: v for r in MACHINES if (v:=candidate(r,data)) is not None}
    if not matches:
        return {"mode":"filters","items":[], "warning":None,
                "message":"Chưa có bộ phù hợp. Hãy kiểm tra trần giá và từng điều kiện bắt buộc."}
    query = " ".join(data.purposes).strip()
    mode,warning = "filters",None
    scores = {k:0.0 for k in matches}
    if query:
        mode = "keyword"
        eligible = [r for r in MACHINES if r["sku"] in matches]
        docs = [describe(r) for r in eligible]
        keyword = {p["sku"]:len(tokens(query)&tokens(t)) for p,t in zip(eligible,docs)}
        ranks = [sorted(matches,key=lambda k: (-keyword[k],k))]
        if provider.enabled():
            try:
                values = provider.similarity(query,docs)
                semantic = {p["sku"]:v for p,v in zip(eligible,values)}
                ranks.append(sorted(matches,key=lambda k:(-semantic[k],k)))
                mode = "hybrid"
            except provider.Unavailable as exc:
                warning = str(exc)
        elif provider.MODE == "gemini":
            warning = "MISSING_KEY"
        for ordering in ranks:
            for position, sku in enumerate(ordering, 1):
                scores[sku] += 1/(60+position)
    ordered = sorted(matches, key=lambda k:(-scores[k],matches[k]["total_vnd"],k))
    return {"mode":mode, "warning":warning, "items":[matches[k] for k in ordered[:3]],
            "message":f"{len(ordered)} phương án đạt điều kiện. Hiển thị tối đa 3."}
