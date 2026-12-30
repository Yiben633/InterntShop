"""Start Uvicorn locally and verify the BE-001 HTTP contract."""

import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

API_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = API_ROOT.parents[1]


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def fetch_json(url: str) -> tuple[int, dict, str | None]:
    try:
        with urlopen(url, timeout=1) as response:
            return response.status, json.loads(response.read()), response.headers.get("X-Request-ID")
    except HTTPError as error:
        return error.code, json.loads(error.read()), error.headers.get("X-Request-ID")


def main() -> int:
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    for name in (
        "DATABASE_URL_DEV",
        "DATABASE_URL_TEST",
        "DATABASE_MIGRATION_URL_DEV",
        "DATABASE_MIGRATION_URL_TEST",
        "GEMINI_API_KEY",
        "GEMINI_INTENT_MODEL",
        "GEMINI_EMBEDDING_MODEL",
        "INTENTSHOP_AI_MODE",
    ):
        env.pop(name, None)
    env["DATABASE_URL_DEV"] = ""
    env["DATABASE_URL_TEST"] = ""
    env["INTENTSHOP_DB_TARGET"] = "dev"
    env["PYTHON_DOTENV_DISABLED"] = "1"

    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--app-dir",
        str(API_ROOT),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-access-log",
    ]
    process = subprocess.Popen(
        command,
        cwd=WORKSPACE_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            if process.poll() is not None:
                output = process.stdout.read() if process.stdout else ""
                raise RuntimeError(f"Uvicorn exited during startup. Output: {output}")
            try:
                live_status, live_body, live_request_id = fetch_json(
                    f"{base_url}/api/v1/health/live"
                )
                if live_status == 200:
                    break
            except (OSError, URLError):
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError("Uvicorn did not become ready within 30 seconds")
            time.sleep(0.05)

        ready_status, ready_body, ready_request_id = fetch_json(
            f"{base_url}/api/v1/health/ready"
        )
        version_status, version_body, version_request_id = fetch_json(
            f"{base_url}/api/v9/health/live"
        )
        if (live_status, live_body) != (200, {"status": "ok"}):
            raise RuntimeError("Live endpoint returned an unexpected response")
        if not re.fullmatch(r"[0-9a-f]{32}", live_request_id or ""):
            raise RuntimeError("Live response did not include a server request ID")
        ready_error = ready_body.get("error", {})
        if (
            ready_status != 503
            or ready_error.get("code") != "DATABASE_UNAVAILABLE"
            or ready_error.get("retryable") is not True
            or ready_error.get("request_id") != ready_request_id
            or not re.fullmatch(r"[0-9a-f]{32}", ready_request_id or "")
            or "Traceback" in str(ready_body)
        ):
            raise RuntimeError("Ready endpoint did not return a safe 503 without DB config")
        version_error = version_body.get("error", {})
        if (
            version_status != 404
            or version_error.get("code") != "UNSUPPORTED_API_VERSION"
            or version_error.get("request_id") != version_request_id
            or not re.fullmatch(r"[0-9a-f]{32}", version_request_id or "")
            or version_error.get("retryable") is not False
            or version_error.get("message") != "The requested API version is not supported."
        ):
            raise RuntimeError("Unsupported API version did not return its controlled 404")
        if process.poll() is not None:
            raise RuntimeError("Uvicorn exited after serving health requests")
        print("PASS · Uvicorn HTTP · live 200 · ready 503 without DB URLs · v9 controlled 404")
        return 0
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if process.stdout:
            process.stdout.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError) as error:
        print(f"FAIL · {error}", file=sys.stderr)
        raise SystemExit(1) from error
