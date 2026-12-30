#!/usr/bin/env python3
"""Create the top-level workspace folders without changing existing content."""

from pathlib import Path
import os
import sys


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
        if os.path.lexists(target):
            if target.is_symlink():
                conflicts.append(f"{name}/ is a symlink")
            elif not target.is_dir():
                conflicts.append(f"{name}/ exists and is not a directory")
            else:
                existing.append(name)
        else:
            missing.append(name)

    if conflicts:
        raise FileExistsError("; ".join(conflicts))

    created = []
    try:
        for name in missing:
            target = root / name
            target.mkdir()
            created.append((target, False))
            marker = target / ".gitkeep"
            with marker.open("x", encoding="utf-8"):
                created[-1] = (target, True)
    except OSError:
        for target, marker_created in reversed(created):
            marker = target / ".gitkeep"
            if marker_created:
                try:
                    marker.unlink()
                except OSError:
                    pass
            try:
                target.rmdir()
            except OSError:
                pass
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
    except (FileExistsError, NotADirectoryError, OSError) as exc:
        print(f"LỖI · {exc}", file=sys.stderr)
        return 2

    for state, name in results:
        label = "CREATED" if state == "created" else "SKIPPED"
        suffix = "new folder" if state == "created" else "already exists"
        print(f"{label} · {name}/ · {suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
