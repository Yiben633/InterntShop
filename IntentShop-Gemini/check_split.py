"""Offline validator for the future 24/36 evaluation split."""
from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path


for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")


GROUPS = (
    "budget_units",
    "specifications",
    "natural_purpose",
    "negation_correction",
    "accessory_bundle",
    "no_solution",
)
SPLITS = ("development", "test")


def read_csv(path: str | Path, required: set[str]) -> list[dict[str, str]]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        fields = set(reader.fieldnames or ())
        if len(fields) != len(reader.fieldnames or ()):
            raise ValueError(f"{path}: tên cột bị lặp")
        missing = required - fields
        if missing:
            raise ValueError(f"{path}: thiếu cột {', '.join(sorted(missing))}")
        result = []
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{path}: dòng {reader.line_num} lệch số cột")
            result.append(row)
        return result


def normalized_text(text: str) -> str:
    text = text.strip().lower().replace("đ", "d")
    text = unicodedata.normalize("NFD", text)
    text = "".join(char for char in text if unicodedata.category(char) != "Mn")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def assign(families: list[dict[str, str]], seed: str) -> list[dict[str, str]]:
    """Assign whole semantic families, with four of ten per group for development."""
    if not seed.strip():
        raise ValueError("seed trống")
    ids: set[str] = set()
    by_group: dict[str, list[str]] = defaultdict(list)
    for line, row in enumerate(families, 2):
        family_id = row.get("family_id", "").strip()
        group_id = row.get("group_id", "").strip()
        if not family_id or family_id in ids:
            raise ValueError(f"dòng {line}: family_id trống hoặc bị lặp")
        if group_id not in GROUPS:
            raise ValueError(f"dòng {line}: group_id không hợp lệ: {group_id}")
        ids.add(family_id)
        by_group[group_id].append(family_id)

    if len(ids) != 60 or any(len(by_group[group]) != 10 for group in GROUPS):
        raise ValueError("cần đúng 60 family_id, mỗi nhóm có đúng 10")

    result = []
    for group_id in GROUPS:
        ordered = sorted(
            by_group[group_id],
            key=lambda family_id: (
                hashlib.sha256(
                    f"INI-013:v1:{seed}:{group_id}:{family_id}".encode("utf-8")
                ).hexdigest(),
                family_id,
            ),
        )
        for index, family_id in enumerate(ordered):
            result.append({
                "family_id": family_id,
                "group_id": group_id,
                "split": "development" if index < 4 else "test",
            })
    return result


def validate(
    manifest: list[dict[str, str]], queries: list[dict[str, str]], seed: str
) -> list[str]:
    errors: list[str] = []
    family_rows: dict[str, dict[str, str]] = {}
    family_count = Counter()
    split_count = Counter()

    for line, row in enumerate(manifest, 2):
        family_id = row.get("family_id", "").strip()
        group_id = row.get("group_id", "").strip()
        split = row.get("split", "").strip()
        if not family_id:
            errors.append(f"manifest dòng {line}: family_id trống")
            continue
        if family_id in family_rows:
            errors.append(f"manifest dòng {line}: family_id {family_id} bị lặp")
            continue
        if group_id not in GROUPS:
            errors.append(f"manifest dòng {line}: group_id không hợp lệ: {group_id}")
        if split not in SPLITS:
            errors.append(f"manifest dòng {line}: split không hợp lệ: {split}")
        family_rows[family_id] = row
        family_count[group_id] += 1
        split_count[(group_id, split)] += 1

    if len(family_rows) != 60:
        errors.append(f"manifest có {len(family_rows)} family, cần đúng 60")
    for group_id in GROUPS:
        if family_count[group_id] != 10:
            errors.append(f"{group_id}: có {family_count[group_id]} family, cần 10")
        if split_count[(group_id, "development")] != 4:
            errors.append(f"{group_id}: development cần 4 family")
        if split_count[(group_id, "test")] != 6:
            errors.append(f"{group_id}: test cần 6 family")
    if not errors:
        try:
            expected = {
                row["family_id"]: row["split"]
                for row in assign(
                    [{"family_id": family_id, "group_id": row.get("group_id", "").strip()}
                     for family_id, row in family_rows.items()],
                    seed,
                )
            }
            for family_id, row in family_rows.items():
                if row.get("split", "").strip() != expected[family_id]:
                    errors.append(f"{family_id}: split khác phép chia theo seed")
        except ValueError as error:
            errors.append(f"manifest không khớp seed: {error}")

    query_ids: set[str] = set()
    family_queries = Counter()
    normalized_owners: dict[str, set[str]] = defaultdict(set)
    for line, row in enumerate(queries, 2):
        query_id = row.get("query_id", "").strip()
        family_id = row.get("family_id", "").strip()
        text = row.get("text") or ""
        if not query_id or query_id in query_ids:
            errors.append(f"queries dòng {line}: query_id trống hoặc bị lặp")
        query_ids.add(query_id)
        if family_id not in family_rows:
            errors.append(f"queries dòng {line}: family_id không có trong manifest: {family_id}")
            continue
        if row.get("split", "").strip() and row["split"].strip() != family_rows[family_id].get("split", ""):
            errors.append(f"queries dòng {line}: split khác manifest của {family_id}")
        if not row.get("variant", "").strip():
            errors.append(f"queries dòng {line}: variant trống")
        family_queries[family_id] += 1
        key = normalized_text(text)
        if not key:
            errors.append(f"queries dòng {line}: text trống sau chuẩn hóa")
            continue
        normalized_owners[key].add(family_id)

    for family_id in family_rows:
        if family_queries[family_id] == 0:
            errors.append(f"{family_id}: chưa có câu truy vấn")
    for owners in normalized_owners.values():
        if len(owners) > 1:
            splits = {family_rows[family_id].get("split", "") for family_id in owners}
            label = "rò rỉ qua hai tập" if len(splits) > 1 else "gắn vào nhiều family"
            errors.append(
                f"câu sau chuẩn hóa {label} ({', '.join(sorted(owners))})"
            )
    return errors


def self_test() -> None:
    draft = [
        {"family_id": f"F-{group_index:01}-{number:02}", "group_id": group}
        for group_index, group in enumerate(GROUPS, 1)
        for number in range(1, 11)
    ]
    manifest = assign(draft, "intentshop-ini013-v1")
    if assign(list(reversed(draft)), "intentshop-ini013-v1") != manifest:
        raise AssertionError("assignment không ổn định khi đổi thứ tự input")
    queries = [
        {"query_id": f"Q-{row['family_id']}-{variant}", "family_id": row["family_id"],
         "variant": "canonical" if variant == 1 else "paraphrase",
         "text": text}
        for row in manifest
        for variant, text in (
            (1, f"nhu cau laptop mau {row['family_id']}"),
            (2, f"tim may tinh mau {row['family_id']}"),
        )
    ]
    seed = "intentshop-ini013-v1"
    if validate(manifest, queries, seed):
        raise AssertionError("fixture hợp lệ bị từ chối")

    development = next(row for row in manifest if row["split"] == "development")
    test = next(row for row in manifest if row["split"] == "test")
    leaked = [dict(row) for row in queries]
    target = next(row for row in leaked if row["family_id"] == test["family_id"])
    target["text"] = f"NHU CẦU, laptop mẫu {development['family_id']}!"
    if not any("rò rỉ qua hai tập" in error for error in validate(manifest, leaked, seed)):
        raise AssertionError("không phát hiện câu trùng giữa development và test")

    swapped = [dict(row) for row in manifest]
    same_group_dev = next(row for row in swapped
                          if row["group_id"] == development["group_id"]
                          and row["split"] == "development")
    same_group_test = next(row for row in swapped
                           if row["group_id"] == development["group_id"]
                           and row["split"] == "test")
    same_group_dev["split"], same_group_test["split"] = "test", "development"
    if not any("khác phép chia theo seed" in error
               for error in validate(swapped, queries, seed)):
        raise AssertionError("không phát hiện đổi split thủ công sau seed")

    counts = Counter(row["split"] for row in manifest)
    if counts != Counter({"development": 24, "test": 36}):
        raise AssertionError(f"tỉ lệ chia sai: {counts}")
    per_group = Counter((row["group_id"], row["split"]) for row in manifest)
    if any(per_group[(group, split)] != wanted
           for group in GROUPS for split, wanted in (("development", 4), ("test", 6))):
        raise AssertionError("cân bằng theo nhóm bị sai")
    print("SELF-TEST PASS · 60 family, 24 development, 36 test, 6 nhóm 4/6.")
    print("SELF-TEST PASS · biến thể theo family và phát hiện câu trùng qua hai tập.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    assign_parser = subparsers.add_parser("assign", help="tạo manifest từ family và group")
    assign_parser.add_argument("families", help="CSV có family_id,group_id")
    assign_parser.add_argument("output", help="manifest CSV đầu ra")
    assign_parser.add_argument("--seed", required=True)
    check_parser = subparsers.add_parser("check", help="kiểm manifest và câu truy vấn")
    check_parser.add_argument("manifest", help="CSV có family_id,group_id,split")
    check_parser.add_argument("queries", help="CSV có query_id,family_id,variant,text")
    check_parser.add_argument("--seed", required=True)
    subparsers.add_parser("self-test", help="kiểm validator bằng fixture tổng hợp")
    args = parser.parse_args()

    try:
        if args.command == "self-test":
            self_test()
            return 0
        if args.command == "assign":
            rows = read_csv(args.families, {"family_id", "group_id"})
            result = assign(rows, args.seed)
            if Path(args.families).resolve() == Path(args.output).resolve():
                raise ValueError("Tệp đầu ra trùng tệp đầu vào")
            with Path(args.output).open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["family_id", "group_id", "split"])
                writer.writeheader()
                writer.writerows(result)
            print(f"ASSIGN PASS · {len(result)} family, seed={args.seed}")
            return 0
        manifest = read_csv(args.manifest, {"family_id", "group_id", "split"})
        queries = read_csv(args.queries, {"query_id", "family_id", "variant", "text"})
        errors = validate(manifest, queries, args.seed)
        if errors:
            for error in errors:
                print("LỖI ·", error)
            return 1
        print("CHECK PASS · 60 family; mỗi nhóm 4 development và 6 test.")
        print(f"CHECK PASS · {len(queries)} query, không có câu trùng qua family.")
        return 0
    except (OSError, ValueError, csv.Error) as error:
        print("LỖI ·", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
