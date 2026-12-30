#!/usr/bin/env python3
"""Create the top-level workspace folders without changing existing content."""

import os
import stat
import sys
from pathlib import Path

DIRECTORIES = ("apps", "contracts", "data", "docs")


def ensure_structure(root):
    """Create missing folders and tracking markers; return (state, name) rows.

    All targets are checked before the first write. Existing directories and
    their contents are left untouched. A file or symlink at a target path
    aborts the operation before any folder is created.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"Workspace root is not a directory: {root}")

    existing = []
    missing = []
    conflicts = []
    for name in DIRECTORIES:
        target = root / name
        try:
            info = target.lstat()
        except FileNotFoundError:
            missing.append(name)
            continue
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            conflicts.append(f"{name}/ is a link or reparse point")
        elif not stat.S_ISDIR(info.st_mode):
            conflicts.append(f"{name}/ exists and is not a directory")
        else:
            existing.append(name)

    if conflicts:
        raise FileExistsError("; ".join(conflicts))

    created = []
    try:
        for name in missing:
            target = root / name
            target.mkdir()
            created.append((target, None))
            marker = target / ".gitkeep"
            with marker.open("xb") as stream:
                created[-1] = (target, os.fstat(stream.fileno()))
    except OSError:
        for target, original in reversed(created):
            marker = target / ".gitkeep"
            try:
                if original is not None:
                    current = marker.lstat()
                    if current.st_size or not os.path.samestat(current, original):
                        continue
                    marker.unlink()
                target.rmdir()
            except OSError:
                # Never remove a folder recursively if another writer added files.
                print(f"Check incomplete rollback of {target.name}/", file=sys.stderr)
        raise

    return [("created", name) for name in missing] + [
        ("existing", name) for name in existing
    ]


def main():
    root = Path(__file__).resolve().parents[2]
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        results = ensure_structure(root)
    except OSError as exc:
        print(f"LỖI · {exc}", file=sys.stderr)
        return 2

    for state, name in results:
        label = "CREATED" if state == "created" else "SKIPPED"
        suffix = "new folder" if state == "created" else "already exists"
        print(f"{label} · {name}/ · {suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
