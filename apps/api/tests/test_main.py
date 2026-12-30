"""Offline contract tests for API health, errors, and structured logging."""

import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))

from app.main import app, create_app
from app.structured_logging import create_access_logger


def assert_error_envelope(test: unittest.TestCase, response: httpx.Response, code: str) -> dict:
    body = response.json()
    test.assertEqual(set(body), {"error"})
    error = body["error"]
    test.assertEqual(error["code"], code)
    test.assertIsInstance(error["message"], str)
    test.assertIsInstance(error["retryable"], bool)
    test.assertEqual(error["request_id"], response.headers["x-request-id"])
    test.assertRegex(error["request_id"], r"^[0-9a-f]{32}$")
    test.assertNotIn("Traceback", response.text)
    return error


class ApiV1Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.log_stream = io.StringIO()
        self.log_handler = app.state.access_logger.handlers[0]
        self.original_log_stream = self.log_handler.stream
        self.log_handler.stream = self.log_stream
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.log_handler.stream = self.original_log_stream

    async def test_liveness_returns_ok_without_database_configuration(self) -> None:
        with patch("app.database.load_database_settings", return_value={}):
            response = await self.client.get(
                "/api/v1/health/live", headers={"X-Request-ID": "client-controlled"}
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertTrue(response.headers["content-type"].startswith("application/json"))
        self.assertNotEqual(response.headers["x-request-id"], "client-controlled")
        self.assertRegex(response.headers["x-request-id"], r"^[0-9a-f]{32}$")

    async def test_readiness_returns_ok_when_database_query_succeeds(self) -> None:
        engine = create_engine(
            "sqlite+pysqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        factory = sessionmaker(bind=engine, class_=Session)
        try:
            with patch("app.database.get_session_factory", return_value=factory):
                response = await self.client.get("/api/v1/health/ready")
        finally:
            engine.dispose()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    async def test_readiness_returns_safe_503_without_database_configuration(self) -> None:
        with patch("app.database.load_database_settings", return_value={}):
            response = await self.client.get("/api/v1/health/ready")

        self.assertEqual(response.status_code, 503)
        error = assert_error_envelope(self, response, "DATABASE_UNAVAILABLE")
        self.assertEqual(error["message"], "Database is not ready.")
        self.assertTrue(error["retryable"])

    async def test_liveness_stays_ok_when_database_query_fails(self) -> None:
        class FailingSession(Session):
            def execute(self, statement, *args, **kwargs):
                raise OperationalError(
                    "SELECT 1", {}, RuntimeError("private-database-detail")
                )

        factory = sessionmaker(class_=FailingSession)
        with patch("app.database.get_session_factory", return_value=factory):
            live = await self.client.get("/api/v1/health/live")
            ready = await self.client.get("/api/v1/health/ready")

        self.assertEqual(live.status_code, 200)
        self.assertEqual(live.json(), {"status": "ok"})
        self.assertEqual(ready.status_code, 503)
        assert_error_envelope(self, ready, "DATABASE_UNAVAILABLE")
        self.assertNotIn("private-database-detail", ready.text)
        self.assertNotIn("Traceback", ready.text)

    async def test_unsupported_versions_return_controlled_404(self) -> None:
        for path in (
            "/api/v0/health/live",
            "/api/v2/health/ready",
            "/api/v1.1/health/live",
            "/api/v2",
        ):
            with self.subTest(path=path):
                response = await self.client.get(path)
                self.assertEqual(response.status_code, 404)
                error = assert_error_envelope(self, response, "UNSUPPORTED_API_VERSION")
                self.assertEqual(
                    error["message"], "The requested API version is not supported."
                )

    async def test_unknown_route_inside_supported_version_remains_not_found(self) -> None:
        response = await self.client.get("/api/v1/not-a-route")

        self.assertEqual(response.status_code, 404)
        assert_error_envelope(self, response, "NOT_FOUND")

    async def test_wrong_method_is_rejected_without_changing_health(self) -> None:
        response = await self.client.post("/api/v1/health/live", json={"status": "down"})

        self.assertEqual(response.status_code, 405)
        assert_error_envelope(self, response, "METHOD_NOT_ALLOWED")
        live_response = await self.client.get("/api/v1/health/live")
        self.assertEqual(live_response.json(), {"status": "ok"})

    async def test_successful_requests_receive_distinct_server_request_ids(self) -> None:
        first = await self.client.get("/api/v1/health/live")
        second = await self.client.get("/api/v1/health/live")

        self.assertNotEqual(first.headers["x-request-id"], second.headers["x-request-id"])
        self.assertRegex(first.headers["x-request-id"], r"^[0-9a-f]{32}$")

    async def test_validation_errors_only_expose_safe_field_paths_and_codes(self) -> None:
        class ValidationProbe(BaseModel):
            quantity: int

        log_stream = io.StringIO()
        test_app = create_app(logger=create_access_logger(log_stream))

        @test_app.post("/api/v1/_test/validation", include_in_schema=False)
        async def validation_probe(payload: ValidationProbe) -> dict[str, int]:
            return {"quantity": payload.quantity}

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=test_app),
            base_url="http://testserver",
        ) as client:
            response = await client.post(
                "/api/v1/_test/validation", json={"quantity": "PRIVATE-SENTINEL"}
            )
            missing = await client.post("/api/v1/_test/validation", json={})

        self.assertEqual(response.status_code, 422)
        error = assert_error_envelope(self, response, "VALIDATION_ERROR")
        self.assertFalse(error["retryable"])
        self.assertEqual(error["fields"], [{"path": "/quantity", "code": "INVALID_FIELD"}])
        self.assertNotIn("PRIVATE-SENTINEL", response.text)
        self.assertNotIn("input", response.text)
        self.assertEqual(missing.status_code, 422)
        missing_error = assert_error_envelope(self, missing, "VALIDATION_ERROR")
        self.assertEqual(missing_error["fields"], [{"path": "/quantity", "code": "REQUIRED"}])

    async def test_http_statuses_share_safe_error_contract(self) -> None:
        test_app = create_app(logger=create_access_logger(io.StringIO()))

        @test_app.get("/api/v1/_test/http/{status}", include_in_schema=False)
        async def http_probe(status: int) -> None:
            raise HTTPException(status_code=status, detail="PRIVATE-SENTINEL")

        expected_codes = {
            400: "BAD_REQUEST",
            401: "UNAUTHENTICATED",
            403: "FORBIDDEN",
            409: "CONFLICT",
            429: "RATE_LIMITED",
            503: "DEPENDENCY_UNAVAILABLE",
        }
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=test_app), base_url="http://testserver"
        ) as client:
            for status, code in expected_codes.items():
                with self.subTest(status=status):
                    response = await client.get(f"/api/v1/_test/http/{status}")

                    self.assertEqual(response.status_code, status)
                    error = assert_error_envelope(self, response, code)
                    self.assertEqual(error["retryable"], status in {429, 503})
                    self.assertNotIn("PRIVATE-SENTINEL", response.text)

    async def test_request_logs_are_structured_and_redact_private_data(self) -> None:
        class PrivateRequest(BaseModel):
            chat: str
            password: str

        log_stream = io.StringIO()
        test_app = create_app(logger=create_access_logger(log_stream))

        @test_app.post("/api/v1/_test/private", include_in_schema=False)
        async def private_probe(payload: PrivateRequest) -> dict[str, str]:
            return {"status": "ok"}

        chat = "RAW-CHAT-PRIVATE-SENTINEL"
        password = "BODY-PASSWORD-PRIVATE-SENTINEL"
        query_password = "QUERY-PASSWORD-PRIVATE-SENTINEL"
        cookie = "COOKIE-PRIVATE-SENTINEL"
        authorization = "AUTH-PRIVATE-SENTINEL"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=test_app),
            base_url="http://testserver",
            cookies={"session": cookie},
        ) as client:
            response = await client.post(
                "/api/v1/_test/private",
                params={"password": query_password},
                json={"chat": chat, "password": password},
                headers={"Authorization": authorization},
            )

        self.assertEqual(response.status_code, 200)
        lines = log_stream.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])
        self.assertEqual(
            set(record),
            {
                "timestamp",
                "level",
                "event",
                "request_id",
                "method",
                "route",
                "status_code",
                "duration_ms",
            },
        )
        self.assertEqual(record["event"], "http_request")
        self.assertEqual(record["method"], "POST")
        self.assertEqual(record["route"], "/api/v1/_test/private")
        self.assertEqual(record["status_code"], 200)
        self.assertEqual(record["request_id"], response.headers["x-request-id"])
        self.assertIsInstance(record["duration_ms"], (int, float))
        for secret in (chat, password, query_password, cookie, authorization):
            self.assertNotIn(secret, lines[0])

    async def test_internal_errors_hide_exception_text_and_tracebacks(self) -> None:
        log_stream = io.StringIO()
        test_app = create_app(logger=create_access_logger(log_stream))

        @test_app.get("/api/v1/_test/internal", include_in_schema=False)
        async def internal_probe() -> None:
            raise RuntimeError("PRIVATE-SENTINEL")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=test_app, raise_app_exceptions=False),
            base_url="http://testserver",
        ) as client:
            response = await client.get("/api/v1/_test/internal")

        self.assertEqual(response.status_code, 500)
        error = assert_error_envelope(self, response, "INTERNAL_ERROR")
        self.assertFalse(error["retryable"])
        self.assertEqual(error["message"], "An unexpected error occurred.")
        self.assertNotIn("PRIVATE-SENTINEL", response.text)
        self.assertNotIn("PRIVATE-SENTINEL", log_stream.getvalue())
        self.assertNotIn("Traceback", log_stream.getvalue())
        log_records = [json.loads(line) for line in log_stream.getvalue().splitlines()]
        self.assertEqual(len(log_records), 1)
        self.assertEqual(log_records[0]["status_code"], 500)
        self.assertEqual(log_records[0]["request_id"], response.headers["x-request-id"])
        self.assertNotIn("exception", log_records[0])

    async def test_openapi_documents_only_the_versioned_health_routes(self) -> None:
        response = await self.client.get("/openapi.json")

        self.assertEqual(response.status_code, 200)
        document = response.json()
        self.assertEqual(document["info"]["title"], "IntentShop API")
        self.assertEqual(document["info"]["version"], "0.1.0")
        self.assertEqual(
            set(document["paths"]),
            {"/api/v1/health/live", "/api/v1/health/ready"},
        )
        self.assertIn("503", document["paths"]["/api/v1/health/ready"]["get"]["responses"])
        response_503 = document["paths"]["/api/v1/health/ready"]["get"]["responses"]["503"]
        self.assertIn("application/json", response_503["content"])
        self.assertEqual(
            response_503["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1],
            "ErrorEnvelope",
        )

    async def test_api_docs_are_available(self) -> None:
        response = await self.client.get("/docs")

        self.assertEqual(response.status_code, 200)
        self.assertIn("IntentShop API", response.text)


if __name__ == "__main__":
    unittest.main()
