"""IntentShop local API slice. Local, stateless, no purchases."""
import csv
import re
import unicodedata
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Literal

import provider
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="IntentShop · Trợ lý Gemini", version="3.0.0", redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
with (ROOT / "catalog.csv").open(encoding="utf-8-sig", newline="") as f:
    CATALOG = list(csv.DictReader(f))
for row in CATALOG:
    for column in ("price_vnd", "stock", "ram_gb", "ssd_gb", "vram_gb", "weight_g"):
        row[column] = int(row[column]) if row[column] else None
AVAILABLE = [r for r in CATALOG if r["active"] == "1" and int(r["stock"] or 0) > 0]
MACHINES = [r for r in AVAILABLE if r["category"] == "laptop"]
MICE = [r for r in AVAILABLE if r["category"] == "mouse"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class ErrorDetail(Strict):
    code: Literal["CHECK_INPUT"]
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
    exclude_discrete: bool
    mouse: bool
    purposes: list[str]
    evidence: list[str]
    clarification: str | None

    @model_validator(mode="after")
    def check_fields(self):
        if self.discrete and self.exclude_discrete:
            raise ValueError("Yêu cầu GPU rời mâu thuẫn.")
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
    budget_scope: Literal["laptop", "basket"] = Field(
        default="basket", description="Bắt buộc chọn phạm vi nếu có trần giá và kèm chuột."
    )
    ram_gb: int | None = Field(default=None, ge=1, le=4096)
    vram_gb: int | None = Field(default=None, ge=1, le=1024)
    weight_g: int | None = Field(default=None, ge=1, le=30000)
    discrete: bool = False
    exclude_discrete: bool = Field(default=False, description="Loại GPU rời. Không bật cùng discrete.")
    mouse: bool = False
    purposes: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("confirmed", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("Cần xác nhận rõ ràng.")
        return value

    @model_validator(mode="after")
    def validate_selection(self):
        if self.discrete and self.exclude_discrete:
            raise ValueError("Yêu cầu GPU rời mâu thuẫn.")
        if self.mouse and self.amount_vnd and "budget_scope" not in self.model_fields_set:
            raise ValueError("Chọn phạm vi áp dụng trần khi kèm chuột.")
        if (self.amount_vnd is None) != (self.budget_op == "none"):
            raise ValueError("Chọn trần hoặc bỏ giới hạn.")
        if any(not p or len(p)>80 for p in self.purposes):
            raise ValueError("Mục đích quá dài.")
        return self


class Readiness(Strict):
    catalog: Literal["synthetic"]
    available_laptops: int
    mode: Literal["local", "gemini"]
    config_warning: Literal["MISSING_KEY"] | None
    provider_checked: Literal[False]


class IntentResponse(Strict):
    mode: Literal["local", "gemini"]
    warning: str | None
    intent: Intent
    question: str | None
    requires_confirmation: Literal[True]


class Product(Strict):
    sku: str
    name: str
    price_vnd: int = Field(gt=0)


class Recommendation(Product):
    mouse: Product | None
    total_vnd: int = Field(gt=0)
    budget_left_vnd: int | None = Field(ge=0)
    facts: list[str]


class Recommendations(Strict):
    mode: Literal["filters", "keyword", "hybrid"]
    warning: str | None
    items: list[Recommendation] = Field(max_length=3)
    message: str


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
    pattern = r"(?<![\d.,])(\d{1,3}(?:[. ]\d{3}){1,3}|\d+(?:[.,]\d+)?)\s*(trieu|tr|k|vnd|dong|d)\b"
    for m in re.finditer(pattern, text):
        value, unit = m.groups()
        mult = {"tr": 1000000, "trieu": 1000000, "k": 1000}.get(unit, 1)
        value = value.replace(" ", "")
        if mult == 1 and re.fullmatch(r"\d{1,3}(?:\.\d{3})+", value):
            value = value.replace(".", "")
        elif value.count(".") > 1:
            continue
        if len(value) > 16:
            continue
        amount = Decimal(value.replace(",", ".")) * mult
        if 0 < amount <= 10**10 and int(amount) == amount:
            yield int(amount), m.start()


def feature_text(text):
    normalized = " ".join(clean(text).split())
    return re.sub(r"\bcard (?:do hoa )?roi\b", "gpu roi", normalized)


CAPACITY_PREFIX = r"\s*(?:co\s+)?(?:(?:toi thieu|tu|it nhat|>=|≥)\s*)?"
WEIGHT_LIMIT = r"(?:toi da|khong qua|<=|≤)\s*(\d{1,5}(?:[.,]\d{1,3})?)\s*(kg|g)\b"
OPTIONAL_WEIGHT = re.compile(
    r"\b(?:uu tien|khong can)\s+(?:(?:may|laptop)\s+)?(?:(?:can nang|nang|khoi luong)\s+)?"
    + WEIGHT_LIMIT
)
OPTIONAL_FEATURE = re.compile(
    r"\b(?:khong chap nhan|khong muon|khong can|khong lay|khong|uu tien)\s+"
    r"(?P<feature>gpu roi|vram|ram|chuot)\b"
    rf"(?:(?:\s+vram)?{CAPACITY_PREFIX}\d+\s*(?:gb|g)\b(?:\s+vram\b)?)?"
)


def local_parse(original: str) -> Intent:
    text = feature_text(original)
    amounts = list(money(text))
    amount: int | None = None
    op: Literal["lt", "lte", "approx", "none"] = "none"
    if len(amounts) == 1:
        amount, pos = amounts[0]
        before = text[:pos].rstrip()
        if before.endswith(("duoi", "it hon", "<")):
            op = "lt"
        elif before.endswith(("toi da", "khong qua", "khong vuot", "<=", "tran")):
            op = "lte"
        else:
            op = "approx"

    # Remove only the qualified phrase, preserving adjacent hard requirements.
    exclude_discrete = bool(re.search(r"\bkhong (?:chap nhan|muon) gpu roi\b", text))
    required = OPTIONAL_WEIGHT.sub(" ", OPTIONAL_FEATURE.sub(" ", text))

    def size(label, maximum):
        match = re.search(rf"\b(?:{label})\b{CAPACITY_PREFIX}(\d{{1,4}})\s*(?:gb|g)\b", required)
        if match and 0 < int(match[1]) <= maximum:
            return int(match[1])
        return None
    ram = size("ram", 4096)
    vram = size("vram|gpu roi|gpu", 1024)
    weight = re.search(WEIGHT_LIMIT, required)
    grams = int(Decimal(weight[1].replace(",", ".")) * (1000 if weight[2]=="kg" else 1)) if weight else None
    if grams is not None and not 0 < grams <= 30000:
        grams = None
    mouse = bool(re.search(r"\bchuot\b", required))
    discrete = bool(re.search(r"\bgpu roi\b", required))
    clarification = None
    if discrete and exclude_discrete:
        discrete = exclude_discrete = False
        clarification = "Bạn muốn dùng hay loại trừ GPU rời?"
    elif any(m[0].startswith("uu tien") for m in OPTIONAL_WEIGHT.finditer(text)) or re.search(
            r"\buu tien (?:ram|vram|gpu roi|chuot)\b", text):
        clarification = "Bản thử chưa xếp hạng theo ưu tiên này. Hãy kiểm tra các yêu cầu bắt buộc."
    scope: Literal["laptop", "basket", "unknown"] = "unknown"
    if re.search(r"\b(?:ca bo|ca (?:may|laptop) va (?:chuot|phu kien)|tong cong|tong ngan sach)\b", text):
        scope = "basket"
    elif re.search(r"\b(?:rieng|chi cho) (?:may|laptop)\b", text):
        scope = "laptop"
    game = "chơi game nhẹ" if "choi game nhe" in text else "chơi game"
    purposes = [p for p in ("lập trình","học AI",game,"văn phòng","đồ họa","đa nhiệm")
                if clean(p) in text]
    return Intent(amount_vnd=amount, budget_op=op, budget_scope=scope, ram_gb=ram,
                  vram_gb=vram, weight_g=grams, discrete=discrete, mouse=mouse,
                  exclude_discrete=exclude_discrete, purposes=purposes, evidence=[], clarification=clarification)


def verify(intent, text, base=None):
    if base is None:
        base = local_parse(text)
    source = feature_text(text)
    if any(not phrase or phrase not in text for phrase in intent.evidence):
        raise ValueError("evidence")
    if any(clean(purpose) not in clean(text) for purpose in intent.purposes):
        raise ValueError("purpose")
    if intent.amount_vnd is not None and intent.amount_vnd not in [n for n,_ in money(source)]:
        raise ValueError("amount")
    # A quantity for one component cannot justify another component's capacity.
    unassigned = re.sub(rf"\b(?:ram|vram|gpu roi|gpu|ssd)\b{CAPACITY_PREFIX}\d+\s*(?:gb|g)\b",
                        " ", source)
    for field, label in (("ram_gb", "ram"), ("vram_gb", "vram|gpu")):
        n = getattr(intent, field)
        if (n is not None and getattr(base, field) is None
                and not re.search(rf"(?<![\w.,]){n}\s*(?:gb|g)\s+(?:{label})\b", unassigned)):
            raise ValueError("capacity")
    if OPTIONAL_WEIGHT.search(source) and intent.weight_g != base.weight_g:
        raise ValueError("weight")
    if intent.weight_g is not None:
        weights = [Decimal(s.replace(",", "."))*(1000 if u=="kg" else 1)
                   for s,u in re.findall(r"(\d+(?:[.,]\d+)?)\s*(kg|g)\b",source)]
        if intent.weight_g not in weights:
            raise ValueError("weight")
    if base.amount_vnd and (intent.amount_vnd != base.amount_vnd or intent.budget_op != base.budget_op):
        raise ValueError("budget")
    check_scope = base.budget_scope != "unknown" or (base.mouse and base.amount_vnd is not None)
    if check_scope and base.budget_scope != intent.budget_scope:
        raise ValueError("budget_scope")
    for field in ("ram_gb", "vram_gb", "weight_g"):
        expected = getattr(base, field)
        if expected is not None and expected != getattr(intent, field):
            raise ValueError(field)
    for match in OPTIONAL_FEATURE.finditer(source):
        field = {"ram":"ram_gb", "vram":"vram_gb", "gpu roi":"vram_gb", "chuot":"mouse"}[match["feature"]]
        if getattr(intent, field) != getattr(base, field):
            raise ValueError(field)
    if (intent.discrete, intent.exclude_discrete, intent.mouse) != (base.discrete, base.exclude_discrete, base.mouse):
        raise ValueError("gpu_or_mouse")
    if re.search(r"\b(khoang|tam|uoc chung)\s+\d",source) and intent.budget_op in ("lt","lte"):
        raise ValueError("approx")
    return intent


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(ROOT/"index.html")


@app.get("/api/v1/health/ready", response_model=Readiness)
def ready():
    return {"catalog": "synthetic", "available_laptops": len(MACHINES),
            "mode": "gemini" if provider.enabled() else "local",
            "config_warning": "MISSING_KEY" if provider.MODE == "gemini" and not provider.KEY else None,
            "provider_checked": False}


@app.post("/api/v1/ai/intent", response_model=IntentResponse, responses={
    422: {"model": ErrorEnvelope, "description": "Input không hợp lệ."}
})
def parse(data: Question):
    mode, warning = "local", None
    parsed = local_parse(data.text)
    if provider.enabled():
        try:
            raw = provider.extract(data.text, Intent.model_json_schema())
            parsed = verify(Intent.model_validate_json(raw), data.text, parsed)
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


def laptop_facts(r, *, for_ranking=False):
    facts = [f"{label} {r[field]} GB" if r[field] is not None else f"Chưa rõ {label}"
             for field, label in (("ram_gb", "RAM"), ("ssd_gb", "SSD"))]
    if r["gpu_type"] == "discrete":
        facts.append(f'GPU rời {r["vram_gb"]} GB VRAM' if r["vram_gb"] is not None
                     else "GPU rời · Chưa rõ VRAM")
    elif r["gpu_type"] == "integrated":
        facts.append("đồ họa tích hợp" if for_ranking else "GPU tích hợp")
    else:
        facts.append("Chưa rõ loại GPU")
    missing_weight = "chưa rõ khối lượng" if for_ranking else "Chưa rõ cân nặng"
    facts.append(f'{r["weight_g"]} g' if r["weight_g"] is not None else missing_weight)
    return facts


def describe(r):
    tags = r["tags"].replace("_", " ").replace("+", ", ")
    return f'{r["name"]}, laptop ' + ", ".join(laptop_facts(r, for_ranking=True) + [tags])


def candidate(r, filters):
    for field in ("ram_gb", "vram_gb"):
        minimum = getattr(filters, field)
        if minimum is not None and (r[field] is None or r[field] < minimum):
            return None
    if filters.discrete and r["gpu_type"]!="discrete":
        return None
    if filters.exclude_discrete and r["gpu_type"] != "integrated":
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
    facts = laptop_facts(r)
    if mouse:
        facts.append(f'Chuột {mouse["sku"]} dùng cổng {mouse["requires_port"]} có trên máy')
    return {"sku": r["sku"], "name": r["name"], "price_vnd": r["price_vnd"],
            "mouse": None if not mouse else {k:mouse[k] for k in ("name","sku","price_vnd")},
            "total_vnd":total, "budget_left_vnd":filters.amount_vnd-check if filters.amount_vnd else None,
            "facts":facts}


def tokens(s):
    return set(re.findall(r"[a-z0-9]+",clean(s)))


@app.post("/api/v1/ai/recommendations", response_model=Recommendations, responses={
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
