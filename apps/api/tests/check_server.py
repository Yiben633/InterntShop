"""Start Uvicorn locally and verify HTTP and private-data-safe JSON logs."""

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
        private_status, private_body, private_request_id = fetch_json(
            f"{base_url}/api/v1/no-such-route?password=UVICORN-ACCESS-PRIVATE-SENTINEL"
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
        private_error = private_body.get("error", {})
        if (
            private_status != 404
            or private_error.get("code") != "NOT_FOUND"
            or private_error.get("request_id") != private_request_id
            or not re.fullmatch(r"[0-9a-f]{32}", private_request_id or "")
        ):
            raise RuntimeError("Unknown route did not return its controlled 404")
        if process.poll() is not None:
            raise RuntimeError("Uvicorn exited after serving health requests")
        process.terminate()
        try:
            process_output = process.communicate(timeout=5)[0]
        except subprocess.TimeoutExpired:
            process.kill()
            process_output = process.communicate(timeout=5)[0]
        log_records = []
        for line in process_output.splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict) and record.get("event") == "http_request":
                log_records.append(record)

        expected_logs = {
            live_request_id: ("GET", 200),
            ready_request_id: ("GET", 503),
            version_request_id: ("GET", 404),
            private_request_id: ("GET", 404),
        }
        logs_by_id = {record.get("request_id"): record for record in log_records}
        for request_id, (method, status) in expected_logs.items():
            record = logs_by_id.get(request_id)
            if (
                record is None
                or record.get("method") != method
                or record.get("status_code") != status
                or not isinstance(record.get("duration_ms"), (int, float))
            ):
                raise RuntimeError("Uvicorn did not emit the expected JSON request log")
        if "UVICORN-ACCESS-PRIVATE-SENTINEL" in process_output:
            raise RuntimeError("Uvicorn access log exposed a private query value")
        print("PASS · Uvicorn HTTP + JSON logs · live 200 · ready 503 · private query redacted")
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
