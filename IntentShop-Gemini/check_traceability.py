"""Validate P0 requirement-to-module/test/evidence traceability offline."""
import csv
import re
import sys
from pathlib import Path


for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")


ROOT = Path(__file__).resolve().parent.parent
MATRIX = ROOT / "docs" / "qa" / "S01" / "INI-014-traceability.csv"
CASES = ROOT / "IntentShop-Gemini" / "acceptance.csv"
REQUIREMENTS = {f"Q{number:02}" for number in range(1, 11)}
MODULES = {f"M{number:02}" for number in range(1, 17)}
STATUSES = {"NOT RUN", "PARTIAL", "PASS", "FAIL", "BLOCKED", "N/A"}


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def check() -> list[str]:
    errors: list[str] = []
    matrix_rows = rows(MATRIX)
    case_rows = rows(CASES)
    accepted_case_ids = {row["case_id"] for row in case_rows}
    case_modules = {row["case_id"]: row["module"] for row in case_rows}
    found: dict[str, dict[str, str]] = {}
    required_fields = (
        "requirement",
        "module_ids",
        "test_case_ids",
        "evidence_refs",
        "evidence_to_capture",
        "runtime_status",
    )

    for line, row in enumerate(matrix_rows, 2):
        requirement_id = row.get("requirement_id", "").strip()
        if requirement_id not in REQUIREMENTS:
            errors.append(f"dòng {line}: mã yêu cầu không hợp lệ: {requirement_id}")
            continue
        if requirement_id in found:
            errors.append(f"dòng {line}: {requirement_id} bị lặp")
            continue
        found[requirement_id] = row
        for field in required_fields:
            if not row.get(field, "").strip():
                errors.append(f"{requirement_id}: thiếu {field}")

        modules = [value.strip() for value in row.get("module_ids", "").split("|")]
        if not modules or any(module not in MODULES for module in modules):
            errors.append(f"{requirement_id}: module_ids không hợp lệ")

        test_ids = [value.strip() for value in row.get("test_case_ids", "").split("|")]
        if not test_ids or any(not re.fullmatch(r"T\d{2}", case_id) for case_id in test_ids):
            errors.append(f"{requirement_id}: test_case_ids không hợp lệ")
        for case_id in test_ids:
            if case_id not in accepted_case_ids:
                errors.append(f"{requirement_id}: không tìm thấy {case_id} trong acceptance.csv")
            elif case_modules[case_id] not in modules:
                errors.append(
                    f"{requirement_id}: {case_id} thuộc {case_modules[case_id]}, "
                    "không có module trong module_ids"
                )

        evidence = [value.strip() for value in row.get("evidence_refs", "").split("|")]
        if not evidence:
            errors.append(f"{requirement_id}: thiếu evidence_refs")
        for relative_path in evidence:
            if relative_path and not (ROOT / relative_path).is_file():
                errors.append(f"{requirement_id}: không tìm thấy bằng chứng {relative_path}")

        status = row.get("runtime_status", "").strip()
        if status not in STATUSES:
            errors.append(f"{requirement_id}: runtime_status không hợp lệ: {status}")

    missing = REQUIREMENTS - found.keys()
    for requirement_id in sorted(missing):
        errors.append(f"thiếu yêu cầu P0 {requirement_id}")
    if len(found) != len(REQUIREMENTS):
        errors.append(f"có {len(found)} dòng yêu cầu, cần đúng 10")
    return errors


if __name__ == "__main__":
    try:
        problems = check()
    except (OSError, csv.Error, KeyError) as error:
        print("LỖI ·", error)
        raise SystemExit(1)
    if problems:
        for problem in problems:
            print("LỖI ·", problem)
        raise SystemExit(1)
    print("TRACEABILITY PASS · Q01–Q10 đều có module, ca T và đường dẫn bằng chứng.")
    print("Runtime · 34 ca T01–T34 chưa được nghiệm thu trên ứng dụng.")
