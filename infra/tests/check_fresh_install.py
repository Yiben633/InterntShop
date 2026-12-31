"""Measure a full quality-gate install in an isolated copy of tracked sources."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NPM = shutil.which("npm")
IGNORED_PARTS = {
    ".git",
    ".mypy_cache",
    ".next",
    ".ruff_cache",
    ".venv",
    "node_modules",
    "out",
    "__pycache__",
}


def source_paths() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
    )
    return [Path(os.fsdecode(item)) for item in result.stdout.split(b"\0") if item]


def copy_clean_sources(destination: Path) -> int:
    copied = 0
    for relative in source_paths():
        if any(part in IGNORED_PARTS for part in relative.parts):
            continue
        if relative.name == ".env" or (
            relative.name.startswith(".env.") and relative.name != ".env.example"
        ):
            continue
        if relative.suffix.lower() == ".zip":
            continue
        source = ROOT / relative
        if not source.is_file() or source.is_symlink():
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        git_path = relative.as_posix()
        content = subprocess.run(
            ["git", "cat-file", "--filters", f"--path={git_path}", f":{git_path}"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        ).stdout
        target.write_bytes(content)
        shutil.copystat(source, target)
        copied += 1
    return copied


def clean_environment(environ: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy() if environ is None else environ.copy()
    private_prefixes = ("DATABASE_URL_", "DATABASE_MIGRATION_URL_", "GEMINI_", "POSTGRES_")
    private_names = {
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "INTENTSHOP_API_BASE_URL",
        "INTENTSHOP_DB_TARGET",
        "INTENTSHOP_DEMO_PORT",
        "INTENTSHOP_AI_MODE",
        "PYTHONPATH",
        "PYTHONHOME",
        "VIRTUAL_ENV",
        "NODE_AUTH_TOKEN",
        "NPM_TOKEN",
        "NEXT_PUBLIC_API_BASE_URL",
    }
    for name in tuple(env):
        if name in private_names or name.startswith(private_prefixes):
            env.pop(name, None)
    env["PYTHON_DOTENV_DISABLED"] = "1"
    env["NEXT_PUBLIC_API_BASE_URL"] = ""
    return env


def run_step(label: str, command: str, args: list[str], cwd: Path, env: dict[str, str]) -> float:
    started = time.perf_counter()
    result = subprocess.run(
        args,
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=600,
    )
    elapsed = time.perf_counter() - started
    state = "PASS" if result.returncode == 0 else "FAIL"
    print(f"{state} | {label} | exit={result.returncode} | {elapsed:.3f}s | {command}", flush=True)
    if result.stdout:
        print(result.stdout[-1800:].rstrip(), flush=True)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, args)
    return elapsed


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if NPM is None:
        print("FAIL | npm executable not found | exit=2", file=sys.stderr)
        return 2

    print(f"Python host: {sys.version.split()[0]}")
    print(f"Node: {subprocess.check_output([shutil.which('node') or 'node', '--version'], text=True).strip()}")
    print(f"npm: {subprocess.check_output([NPM, "--version"], text=True).strip()}")
    env = clean_environment()

    with tempfile.TemporaryDirectory(prefix="intentshop-qa004-") as temporary:
        fresh_root = Path(temporary) / "workspace"
        copy_started = time.perf_counter()
        copied = copy_clean_sources(fresh_root)
        copy_elapsed = time.perf_counter() - copy_started
        print(f"CLEAN COPY | source files={copied} | {copy_elapsed:.3f}s | no .env, venv, or node_modules")

        python_venv = fresh_root / "IntentShop-Gemini" / ".venv"
        elapsed_total = run_step(
            "Create Python environment",
            "python -m venv IntentShop-Gemini/.venv",
            [sys.executable, "-m", "venv", str(python_venv)],
            fresh_root,
            env,
        )
        python = python_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

        commands = [
            (
                "Initialize isolated Git metadata",
                "git init --quiet",
                ["git", "init", "--quiet"],
                fresh_root,
            ),
            (
                "Initialize workspace",
                "python -B infra/scripts/init_workspace.py",
                [str(python), "-B", "infra/scripts/init_workspace.py"],
                fresh_root,
            ),
            (
                "Validate demo project",
                "python -B IntentShop-Gemini/check.py",
                [str(python), "-B", "IntentShop-Gemini/check.py"],
                fresh_root,
            ),
            (
                "Install pinned Python development dependencies",
                "python -m pip install -r IntentShop-Gemini/requirements-dev.txt",
                [str(python), "-m", "pip", "install", "-r", "IntentShop-Gemini/requirements-dev.txt"],
                fresh_root,
            ),
            (
                "Install locked web dependencies",
                "npm --prefix apps/web ci --include=dev --ignore-scripts --no-audit --no-fund",
                [NPM, "--prefix", "apps/web", "ci", "--include=dev", "--ignore-scripts", "--no-audit", "--no-fund"],
                fresh_root,
            ),
            (
                "Run web quality gates",
                "npm --prefix apps/web run check",
                [NPM, "--prefix", "apps/web", "run", "check"],
                fresh_root,
            ),
            (
                "Lint Python",
                "python -m ruff check apps/api IntentShop-Gemini infra",
                [str(python), "-m", "ruff", "check", "apps/api", "IntentShop-Gemini", "infra"],
                fresh_root,
            ),
            (
                "Type check API",
                "python -m mypy apps/api",
                [str(python), "-m", "mypy", "apps/api"],
                fresh_root,
            ),
            (
                "Type check demo",
                "python -m mypy app.py provider.py run_live.py",
                [str(python), "-m", "mypy", "app.py", "provider.py", "run_live.py"],
                fresh_root / "IntentShop-Gemini",
            ),
            (
                "Test plan, acceptance evidence and phase handoff",
                "python -X utf8 -B -m unittest discover -s IntentShop-Gemini -p test_phase1.py -v",
                [str(python), "-X", "utf8", "-B", "-m", "unittest", "discover",
                 "-s", "IntentShop-Gemini", "-p", "test_phase1.py", "-v"],
                fresh_root,
            ),
            (
                "Test API",
                "python -B -m unittest discover -s apps/api/tests -v",
                [str(python), "-B", "-m", "unittest", "discover", "-s", "apps/api/tests", "-v"],
                fresh_root,
            ),
            (
                "Test offline demo",
                "python -X utf8 -B infra/tests/run_offline_api.py",
                [str(python), "-X", "utf8", "-B", "infra/tests/run_offline_api.py"],
                fresh_root,
            ),
            (
                "Test infrastructure and CI workflow",
                "python -B -m unittest discover -s infra/tests -v",
                [str(python), "-B", "-m", "unittest", "discover", "-s", "infra/tests", "-v"],
                fresh_root,
            ),
            (
                "Build production web app",
                "npm --prefix apps/web run build",
                [NPM, "--prefix", "apps/web", "run", "build"],
                fresh_root,
            ),
        ]

        try:
            for label, command, args, cwd in commands:
                elapsed_total += run_step(label, command, args, cwd, env)
        except subprocess.CalledProcessError as error:
            return error.returncode

        print("Manual actions: none; no database, Docker, or API key used.")
        print(f"Measured setup and checks: {elapsed_total:.3f}s (copy excluded).")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
