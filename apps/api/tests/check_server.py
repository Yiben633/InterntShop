"""Check the production Uvicorn entry point and a separate app with a failing handler."""

import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

API_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = API_ROOT.parents[1]
LIVE = "/api/v1/health/live"
READY = "/api/v1/health/ready"


def run_probe(port: int) -> None:
    """Build before Uvicorn configures logging. This route only exists in the test child."""
    import uvicorn

    sys.path.insert(0, str(API_ROOT))
    from app.main import create_app

    api = create_app()

    @api.post("/api/v1/_probe/{key}")
    async def probe(key: str, payload: dict[str, str]) -> None:
        raise RuntimeError(payload["chat"])

    uvicorn.run(api, host="127.0.0.1", port=port)


def check_http(client: httpx.Client, process: subprocess.Popen, *, probe: bool) -> dict:
    expected = {}

    def check(response: httpx.Response, status: int, template: str, code: str = "") -> None:
        request_id = response.headers.get("x-request-id", "")
        if not re.fullmatch(r"[0-9a-f]{32}", request_id) or request_id in expected:
            raise RuntimeError("Missing or reused request ID")
        if (
            response.status_code != status
            or "PRIVATE-" in response.text
            or "Traceback" in response.text
        ):
            raise RuntimeError("Unexpected or unsafe HTTP response")
        if code:
            error = response.json().get("error", {})
            if (
                error.get("request_id") != request_id
                or error.get("code") != code
                or error.get("retryable") is not (status in {429, 503})
            ):
                raise RuntimeError("Incorrect error contract")
        elif response.json() != {"status": "ok"}:
            raise RuntimeError("Unexpected live response")
        expected[request_id] = (response.request.method, template, status)

    deadline = time.monotonic() + 30
    while process.poll() is None:
        try:
            live = client.get(LIVE)
            break
        except httpx.ConnectError:
            if time.monotonic() >= deadline:
                raise RuntimeError("Uvicorn failed to start within 30 seconds") from None
            time.sleep(0.05)
    else:
        raise RuntimeError("Uvicorn exited during startup")
    check(live, 200, LIVE)
    check(client.get(READY), 503, READY, "DATABASE_UNAVAILABLE")
    check(client.get("/api/v9/health/live"), 404, "unmatched", "UNSUPPORTED_API_VERSION")
    check(client.get("/api/v1/PRIVATE-path?password=PRIVATE-query"), 404, "unmatched", "NOT_FOUND")
    logout = "/api/v1/auth/logout"
    check(
        client.post(logout, headers={"Origin": f"{str(client.base_url).rstrip('/')}?"}),
        403,
        logout,
        "CSRF_VALIDATION_FAILED",
    )
    admin = "/api/v1/admin/access-check"
    check(client.get(admin, headers={"X-User-Role": "admin"}), 401, admin, "UNAUTHENTICATED")
    if probe:
        failed = client.post(
            "/api/v1/_probe/PRIVATE-key?password=PRIVATE-query",
            headers={"Cookie": "session=PRIVATE-cookie", "Authorization": "Bearer PRIVATE-auth"},
            json={"chat": "PRIVATE-chat", "password": "PRIVATE-password"},
        )
        check(failed, 500, "/api/v1/_probe/{key}", "INTERNAL_ERROR")
        check(client.get(LIVE), 200, LIVE)
    return expected


def check_server(*, probe: bool) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DATABASE_", "GEMINI_", "INTENTSHOP_", "POSTGRES_"))
    }
    env.update(PYTHON_DOTENV_DISABLED="1", INTENTSHOP_DB_TARGET="dev", DATABASE_URL_DEV="")
    command = [sys.executable, "-B", "-X", "utf8"]
    if probe:
        command.extend([__file__, "--probe", str(port)])
    else:
        command.extend(
            [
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
        )

    # A traceback can fill a pipe before the child has a chance to serve the next request.
    with TemporaryDirectory() as folder:
        capture = Path(folder) / "server.log"
        with (
            capture.open("wb") as output,
            subprocess.Popen(
                command,
                cwd=WORKSPACE_ROOT,
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
            ) as process,
        ):
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                    expected = check_http(client, process, probe=probe)
                deadline = time.monotonic() + 3
                while capture.read_bytes().count(b"http_request") < len(expected):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Timed out waiting for request logs")
                    time.sleep(0.02)
                if process.poll() is not None:
                    raise RuntimeError("Uvicorn exited while serving requests")
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
        logs = capture.read_text(encoding="utf-8")
        if os.name == "nt":
            # A Windows venv launcher can exit just before its child releases the log.
            deadline = time.monotonic() + 3
            while True:
                try:
                    capture.unlink()
                    break
                except PermissionError as error:
                    if error.winerror != 32 or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)

    if "PRIVATE-" in logs or "Traceback" in logs:
        raise RuntimeError("Server output exposed test data or traceback")
    records = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
    for record in records:
        actual = (record["method"], record["route"], record["status_code"])
        if (
            record["event"] != "http_request"
            or expected.pop(record["request_id"], None) != actual
            or not isinstance(record["duration_ms"], (int, float))
            or record["duration_ms"] < 0
        ):
            raise RuntimeError("Duplicate or incorrect request log")
    if expected:
        raise RuntimeError("Missing JSON request log")
    mode = "prebuilt app" if probe else "CLI"
    print(f"PASS · Uvicorn {mode} · {len(records)} HTTP responses matched safe JSON logs")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--probe":
        run_probe(int(sys.argv[2]))
    else:
        check_server(probe=False)
        check_server(probe=True)
