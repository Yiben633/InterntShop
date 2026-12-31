"""Cross-check the P0 matrix and runtime ledger against the main plan."""
import csv
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MATRIX = ROOT / "docs" / "qa" / "S01" / "INI-014-traceability.csv"
CASES = ROOT / "IntentShop-Gemini" / "acceptance.csv"
PLAN = ROOT / "Videcode" / "IntentShop-VibeCoding-Master-Plan-V3.md"
REQUIREMENTS = {f"Q{number:02}" for number in range(1, 11)}
CASE_IDS = {f"T{number:02}" for number in range(1, 35)}
STATUSES = {"NOT RUN", "PASS", "FAIL", "BLOCKED", "N/A"}


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f"{path.name} thiếu tiêu đề hoặc lặp tên cột")
        result = list(reader)
        if any(None in row or None in row.values() for row in result):
            raise ValueError(f"{path.name} có dòng lệch số cột")
        return result


def plan_rows(doc, prefix, expected):
    result = {}
    for line in re.findall(rf"^\| {prefix}\d\d \|.*$", doc, re.M):
        code, *fields = (cell.strip() for cell in line.strip("|").split("|"))
        if code in result or len(fields) != 3:
            raise ValueError(f"{code} lặp hoặc sai số cột trong kế hoạch")
        result[code] = fields
    if set(result) != expected:
        raise ValueError(f"Kế hoạch sai danh sách mã {prefix}")
    return result


def expand_ids(spec, prefix):
    ids = set()
    for part in spec.split(","):
        match = re.fullmatch(rf"{prefix}(\d\d)(?:[–-]{prefix}(\d\d))?", part.strip())
        if not match or (match[2] and match[2] < match[1]):
            raise ValueError(f"Dải mã không hợp lệ {part}")
        for number in range(int(match[1]), int(match[2] or match[1]) + 1):
            ids.add(f"{prefix}{number:02}")
    return ids


def runtime_status(statuses):
    for status in ("FAIL", "BLOCKED", "NOT RUN", "PASS"):
        if status in statuses:
            return status
    return "N/A"


def check():
    errors = []
    doc = PLAN.read_text(encoding="utf-8")
    requirements = plan_rows(doc, "Q", REQUIREMENTS)
    expected_cases = plan_rows(doc, "T", CASE_IDS)
    case_rows = rows(CASES)
    cases = {row["case_id"]: row for row in case_rows}
    if len(cases) != len(case_rows) or set(cases) != CASE_IDS:
        return ["Sổ ca phải có đúng T01–T34, mỗi mã một lần"]
    for code, row in cases.items():
        if [row[k] for k in ("module", "action", "expected")] != expected_cases[code]:
            errors.append(f"{code} lệch module, thao tác hoặc kỳ vọng so với Phụ lục C")
        status = row["status"]
        if status not in STATUSES:
            errors.append(f"{code} sai trạng thái")
        if status == "NOT RUN" and (row["actual"].strip() or row["evidence"].strip()):
            errors.append(f"{code} chưa chạy nhưng đã ghi kết quả hoặc bằng chứng")
        if status in {"PASS", "FAIL"} and not (row["actual"].strip() and row["evidence"].strip()):
            errors.append(f"{code} thiếu kết quả thực tế hoặc bằng chứng")
        if status in {"PASS", "FAIL"} and row["evidence"].startswith("docs/"):
            evidence = (ROOT / row["evidence"].partition("#")[0]).resolve()
            if not evidence.is_relative_to(ROOT / "docs") or not evidence.is_file():
                errors.append(f"{code} không tìm thấy tài liệu bằng chứng")
        if status in {"BLOCKED", "N/A"} and not row["actual"].strip():
            errors.append(f"{code} thiếu lý do {status}")

    found = set()
    for row in rows(MATRIX):
        code = row["requirement_id"]
        if code not in requirements or code in found:
            errors.append(f"Mã yêu cầu sai hoặc lặp {code}")
            continue
        found.add(code)
        name, main_modules, test_spec = requirements[code]
        if row["requirement"] != name or not row["evidence_to_capture"].strip():
            errors.append(f"{code} sai tên yêu cầu hoặc thiếu mô tả bằng chứng")
        tests = expand_ids(test_spec, "T")
        modules = {f"M{m}" for m in expand_ids(main_modules, "")}
        modules.update(expected_cases[t][0] for t in tests)
        for field, required in (("test_case_ids", tests), ("module_ids", modules)):
            actual = row[field].split("|")
            if set(actual) != required or len(actual) != len(required):
                errors.append(f"{code} sai {field}, cần {', '.join(sorted(required))}")
        expected = runtime_status({cases[t]["status"] for t in tests})
        if row["runtime_status"] != expected:
            errors.append(f"{code} lệch sổ ca, cần {expected}")
        refs = row["evidence_refs"].split("|")
        for ref in refs:
            target = (ROOT / ref).resolve()
            if not ref.strip() or Path(ref).is_absolute() or not target.is_relative_to(ROOT) or not target.is_file():
                errors.append(f"{code} đường dẫn bằng chứng không hợp lệ {ref!r}")
        if not any(ref.startswith("docs/") for ref in refs):
            errors.append(f"{code} thiếu tài liệu đối chiếu")
    for code in sorted(REQUIREMENTS - found):
        errors.append(f"Thiếu yêu cầu {code}")
    return errors


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        problems = check()
        counts = Counter(row["status"] for row in rows(CASES))
    except (OSError, csv.Error, KeyError, ValueError) as error:
        raise SystemExit(f"LỖI · {error}")
    if problems:
        raise SystemExit("\n".join(problems))
    print("TRACEABILITY PASS · Q01–Q10 khớp kế hoạch, module, ca thử và đường dẫn bằng chứng.")
    print("Sổ T01–T34 ·", ", ".join(f"{n} {status}" for status, n in sorted(counts.items())))
