"""Offline contract tests for API health, errors, and structured logging."""

import asyncio
import io
import json
import logging
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
from argon2 import PasswordHasher
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))

from app.api.v1.auth import SESSION_COOKIE_NAME, SESSION_COOKIE_SECURE_ENV, RegistrationRequest
from app.login_rate_limit import LoginAttemptLimiter
from app.main import create_app
from app.models import (
    Base,
    Category,
    Inventory,
    LaptopSpec,
    Product,
    StockMovement,
    User,
    UserSession,
)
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
        self.app = create_app(logger=create_access_logger(self.log_stream))
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
            headers={"origin": "http://testserver"},
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()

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

    async def test_inconsistent_databases_fail_before_engine_creation_and_live_skips_db(
        self,
    ) -> None:
        settings = {
            "INTENTSHOP_DB_TARGET": "test",
            "POSTGRES_DB_TEST": "intentshop_dev",
            "DATABASE_URL_TEST": "postgresql://intentshop_app:PRIVATE@localhost/intentshop_dev",
        }
        with (
            patch("app.database.load_database_settings", return_value=settings) as config,
            patch("app.database._session_factory_for_url") as factory,
        ):
            ready = await self.client.get("/api/v1/health/ready")
            live = await self.client.get("/api/v1/health/live")
        config.assert_called_once_with()
        factory.assert_not_called()
        self.assertEqual(ready.status_code, 503)
        assert_error_envelope(self, ready, "DATABASE_UNAVAILABLE")
        self.assertEqual(live.status_code, 200)
        self.assertNotIn("PRIVATE", ready.text + self.log_stream.getvalue())

    async def test_liveness_stays_ok_when_database_query_fails(self) -> None:
        class FailingSession(Session):
            def execute(self, statement, *args, **kwargs):
                raise OperationalError("SELECT 1", {}, RuntimeError("private-database-detail"))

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
            "/api/v0",
            "/api/v1.1",
            "/api/v0/health/live",
            "/api/v2/health/ready",
            "/api/v1.1/health/live",
            "/api/v2",
        ):
            with self.subTest(path=path):
                response = await self.client.get(path)
                self.assertEqual(response.status_code, 404)
                error = assert_error_envelope(self, response, "UNSUPPORTED_API_VERSION")
                self.assertEqual(error["message"], "The requested API version is not supported.")

    async def test_unknown_route_inside_supported_version_remains_not_found(self) -> None:
        response = await self.client.get("/api/v1/not-a-route")

        self.assertEqual(response.status_code, 404)
        assert_error_envelope(self, response, "NOT_FOUND")

    async def test_version_check_behind_a_mount_uses_the_application_path(self) -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, root_path="/shop"),
            base_url="http://testserver/shop/",
        ) as client:
            live = await client.get("api/v1/health/live")
            invalid = await client.get("api/v9/health/live")
        self.assertEqual(live.status_code, 200)
        self.assertEqual(invalid.status_code, 404)
        assert_error_envelope(self, invalid, "UNSUPPORTED_API_VERSION")
        self.assertNotIn("/shop", self.log_stream.getvalue())

    async def test_wrong_method_is_rejected_without_changing_health(self) -> None:
        response = await self.client.post("/api/v1/health/live", json={"status": "down"})

        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.headers["allow"], "GET")
        assert_error_envelope(self, response, "METHOD_NOT_ALLOWED")
        live_response = await self.client.get("/api/v1/health/live")
        self.assertEqual(live_response.json(), {"status": "ok"})

    async def test_successful_requests_receive_distinct_server_request_ids(self) -> None:
        first = await self.client.get("/api/v1/health/live")
        second = await self.client.get("/api/v1/health/live")

        self.assertNotEqual(first.headers["x-request-id"], second.headers["x-request-id"])
        self.assertRegex(first.headers["x-request-id"], r"^[0-9a-f]{32}$")

    async def test_parallel_responses_match_exactly_one_safe_log_per_request(self) -> None:
        paths = {
            "/api/v1/health/live": (200, "/api/v1/health/live"),
            "/api/v1/health/ready": (503, "/api/v1/health/ready"),
            "/api/v1/PRIVATE": (404, "unmatched"),
            "/api/v2/PRIVATE": (404, "unmatched"),
        }
        with patch("app.database.load_database_settings", return_value={}):
            responses = await asyncio.gather(
                *(
                    self.client.get(path + "?key=PRIVATE", headers={"X-Request-ID": "a" * 32})
                    for path in list(paths) * 6
                )
            )
        raw = self.log_stream.getvalue()
        self.assertNotIn("PRIVATE", raw)
        self.assertNotIn("a" * 32, raw)
        records = [json.loads(line) for line in raw.splitlines()]
        by_id = {record["request_id"]: record for record in records}
        self.assertEqual(len(records), len(responses))
        self.assertEqual(len(by_id), len(responses))
        for response in responses:
            request_id = response.headers["x-request-id"]
            record = by_id.pop(request_id)
            status, route = paths[response.request.url.path]
            self.assertEqual(response.status_code, status)
            self.assertEqual(record["status_code"], status)
            self.assertEqual(record["route"], route)
            self.assertEqual(record["level"], "error" if status >= 500 else "info")
            self.assertGreaterEqual(record["duration_ms"], 0)
            if status >= 400:
                self.assertEqual(response.json()["error"]["request_id"], request_id)

    async def test_validation_errors_only_expose_safe_field_paths_and_codes(self) -> None:
        class ValidationProbe(BaseModel):
            quantity: int

        @self.app.post("/api/v1/_test/validation", include_in_schema=False)
        async def validation_probe(payload: ValidationProbe) -> dict[str, int]:
            return {"quantity": payload.quantity}

        response = await self.client.post(
            "/api/v1/_test/validation", json={"quantity": "PRIVATE-SENTINEL"}
        )
        missing = await self.client.post("/api/v1/_test/validation", json={})

        self.assertEqual(response.status_code, 422)
        error = assert_error_envelope(self, response, "VALIDATION_ERROR")
        self.assertFalse(error["retryable"])
        self.assertEqual(error["fields"], [{"path": "/quantity", "code": "INVALID_FIELD"}])
        self.assertNotIn("PRIVATE-SENTINEL", response.text)
        self.assertNotIn("input", response.text)
        self.assertEqual(missing.status_code, 422)
        missing_error = assert_error_envelope(self, missing, "VALIDATION_ERROR")
        self.assertEqual(missing_error["fields"], [{"path": "/quantity", "code": "REQUIRED"}])

    async def test_registration_input_validation_rejects_bad_email_and_blank_password(self) -> None:
        @self.app.post("/api/v1/_test/register", include_in_schema=False)
        async def registration_probe(payload: RegistrationRequest) -> dict[str, bool]:
            return {"accepted": True}

        path = "/api/v1/_test/register"
        secret = "REGISTRATION-PASSWORD-PRIVATE-SENTINEL"
        valid = await self.client.post(
            path, json={"email": " Buyer+one@example.com ", "password": "  safe spaces  "}
        )
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(valid.json(), {"accepted": True})

        for email in ("not-an-email", "buyer@", "@example.invalid", "buyer..two@example.invalid"):
            with self.subTest(email=email):
                response = await self.client.post(path, json={"email": email, "password": secret})
                self.assertEqual(response.status_code, 422)
                error = assert_error_envelope(self, response, "VALIDATION_ERROR")
                self.assertEqual(error["retryable"], False)
                self.assertEqual(error["fields"], [{"path": "/email", "code": "INVALID_FIELD"}])
                self.assertNotIn(secret, response.text + self.log_stream.getvalue())
                self.assertNotIn(email, response.text + self.log_stream.getvalue())

        for password in ("", " \t\r\n "):
            with self.subTest(password=repr(password)):
                response = await self.client.post(
                    path, json={"email": "buyer@example.com", "password": password}
                )
                self.assertEqual(response.status_code, 422)
                error = assert_error_envelope(self, response, "VALIDATION_ERROR")
                self.assertEqual(error["fields"], [{"path": "/password", "code": "INVALID_FIELD"}])
                self.assertNotIn("input", response.text)

        missing = await self.client.post(path, json={"email": "buyer@example.com"})
        self.assertEqual(missing.status_code, 422)
        self.assertEqual(
            assert_error_envelope(self, missing, "VALIDATION_ERROR")["fields"],
            [{"path": "/password", "code": "REQUIRED"}],
        )

        role_injection = await self.client.post(
            path,
            json={
                "email": "buyer@example.com",
                "password": secret,
                "role": "admin",
            },
        )
        self.assertEqual(role_injection.status_code, 422)
        self.assertEqual(
            assert_error_envelope(self, role_injection, "VALIDATION_ERROR")["fields"],
            [{"path": "/", "code": "INVALID_FIELD"}],
        )
        self.assertNotIn(secret, role_injection.text + self.log_stream.getvalue())

    async def test_validation_paths_stop_at_dynamic_keys_and_preserve_known_fields(self) -> None:
        class Item(BaseModel):
            quantity: int

        class Payload(BaseModel):
            model_config = ConfigDict(extra="forbid")
            items: list[Item]
            metadata: dict[str, int]

        @self.app.post("/api/v1/_test/items")
        async def items(payload: Payload, page: int) -> None:
            pass

        path = "/api/v1/_test/items?page=PRIVATE"
        response = await self.client.post(
            path,
            json={
                "items": [{"quantity": "PRIVATE"}],
                "metadata": {"PRIVATE-KEY": "bad"},
                "PRIVATE-EXTRA": 1,
            },
        )
        error = assert_error_envelope(self, response, "VALIDATION_ERROR")
        self.assertEqual(
            {f["path"] for f in error["fields"]}, {"/items/0/quantity", "/metadata", "/", "/page"}
        )
        malformed = await self.client.post(
            path,
            content=b'{"PRIVATE":',
            headers={
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(malformed.status_code, 422)
        self.assertEqual(malformed.json()["error"]["fields"][0]["path"], "/")
        many = await self.client.post(path, json={"items": [{}] * 50})
        self.assertEqual(len(many.json()["error"]["fields"]), 20)
        self.assertNotIn("PRIVATE", response.text + malformed.text + self.log_stream.getvalue())

    async def test_only_protocol_headers_are_forwarded_on_errors(self) -> None:
        @self.app.get("/api/v1/_test/error/{status}")
        async def probe(status: int) -> None:
            raise HTTPException(
                status,
                "PRIVATE",
                headers={
                    "Retry-After": "15",
                    "WWW-Authenticate": "Bearer",
                    "X-Debug": "PRIVATE",
                    "Content-Length": "9999",
                    "x-request-id": "PRIVATE",
                },
            )

        for status in (401, 429, 503):
            response = await self.client.get(f"/api/v1/_test/error/{status}")
            self.assertEqual(response.status_code, status)
            self.assertEqual(response.headers.get("retry-after"), None if status == 401 else "15")
            self.assertEqual(
                response.headers.get("www-authenticate"), "Bearer" if status == 401 else None
            )
            self.assertEqual(int(response.headers["content-length"]), len(response.content))
            self.assertEqual(
                response.headers.get_list("x-request-id"), [response.json()["error"]["request_id"]]
            )
            self.assertNotIn("PRIVATE", str(response.headers) + response.text)

    async def test_http_statuses_share_safe_error_contract(self) -> None:
        @self.app.get("/api/v1/_test/http/{status}", include_in_schema=False)
        async def http_probe(status: int) -> None:
            raise HTTPException(status_code=status, detail="PRIVATE-SENTINEL")

        expected_codes = {
            400: "BAD_REQUEST",
            401: "UNAUTHENTICATED",
            403: "FORBIDDEN",
            409: "CONFLICT",
            429: "RATE_LIMITED",
            500: "INTERNAL_ERROR",
            502: "INTERNAL_ERROR",
            503: "DEPENDENCY_UNAVAILABLE",
        }
        for status, code in expected_codes.items():
            with self.subTest(status=status):
                response = await self.client.get(f"/api/v1/_test/http/{status}")
                self.assertEqual(response.status_code, status)
                error = assert_error_envelope(self, response, code)
                self.assertEqual(error["retryable"], status in {429, 503})
                self.assertNotIn("PRIVATE-SENTINEL", response.text)

    async def test_request_logs_are_structured_and_redact_private_data(self) -> None:
        class PrivateRequest(BaseModel):
            chat: str
            password: str

        @self.app.post("/api/v1/_test/private", include_in_schema=False)
        async def private_probe(payload: PrivateRequest) -> dict[str, str]:
            return {"status": "ok"}

        chat = "RAW-CHAT-PRIVATE-SENTINEL"
        password = "BODY-PASSWORD-PRIVATE-SENTINEL"
        query_password = "QUERY-PASSWORD-PRIVATE-SENTINEL"
        cookie = "COOKIE-PRIVATE-SENTINEL"
        authorization = "AUTH-PRIVATE-SENTINEL"
        self.client.cookies.set("session", cookie)
        response = await self.client.post(
            "/api/v1/_test/private",
            params={"password": query_password},
            json={"chat": chat, "password": password},
            headers={"Authorization": authorization},
        )

        self.assertEqual(response.status_code, 200)
        lines = self.log_stream.getvalue().splitlines()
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

    async def test_unknown_method_is_not_logged_and_other_apps_keep_access_logging(self) -> None:
        response = await self.client.request("PRIVATEDATA", "/api/v1/health/live")
        self.assertEqual(response.status_code, 405)
        log = json.loads(self.log_stream.getvalue())
        self.assertEqual(log["method"], "OTHER")
        self.assertEqual(log["route"], "/api/v1/health/live")
        with self.assertLogs("uvicorn.access", level=logging.INFO) as outside:
            logging.getLogger("uvicorn.access").info("unrelated application")
        self.assertEqual(len(outside.records), 1)

    async def test_internal_errors_hide_exception_text_and_tracebacks(self) -> None:
        @self.app.get("/api/v1/_test/internal", include_in_schema=False)
        async def internal_probe() -> None:
            raise RuntimeError("PRIVATE-SENTINEL")

        response = await self.client.get("/api/v1/_test/internal")

        self.assertEqual(response.status_code, 500)
        error = assert_error_envelope(self, response, "INTERNAL_ERROR")
        self.assertFalse(error["retryable"])
        self.assertEqual(error["message"], "An unexpected error occurred.")
        self.assertNotIn("PRIVATE-SENTINEL", response.text)
        self.assertNotIn("PRIVATE-SENTINEL", self.log_stream.getvalue())
        self.assertNotIn("Traceback", self.log_stream.getvalue())
        log_records = [json.loads(line) for line in self.log_stream.getvalue().splitlines()]
        self.assertEqual(len(log_records), 1)
        self.assertEqual(log_records[0]["status_code"], 500)
        self.assertEqual(log_records[0]["request_id"], response.headers["x-request-id"])
        self.assertNotIn("exception", log_records[0])

    async def test_openapi_documents_versioned_auth_and_health_routes(self) -> None:
        response = await self.client.get("/openapi.json")

        self.assertEqual(response.status_code, 200)
        document = response.json()
        self.assertEqual(document["info"]["title"], "IntentShop API")
        self.assertEqual(document["info"]["version"], "0.1.0")
        self.assertEqual(
            document["components"]["securitySchemes"]["SessionCookie"],
            {"type": "apiKey", "in": "cookie", "name": SESSION_COOKIE_NAME},
        )
        registration_schema = document["components"]["schemas"]["RegistrationRequest"]
        self.assertEqual(set(registration_schema["properties"]), {"email", "password"})
        self.assertFalse(registration_schema["additionalProperties"])
        self.assertEqual(
            document["paths"]["/api/v1/me"]["get"]["security"], [{"SessionCookie": []}]
        )
        self.assertCountEqual(
            document["paths"]["/api/v1/auth/logout"]["post"]["security"],
            [{"SessionCookie": []}, {}],
        )
        self.assertEqual(
            set(document["paths"]),
            {
                "/api/v1/auth/register",
                "/api/v1/auth/login",
                "/api/v1/auth/logout",
                "/api/v1/me",
                "/api/v1/admin/access-check",
                "/api/v1/admin/products",
                "/api/v1/admin/products/{sku}",
                "/api/v1/admin/inventory/{sku}",
                "/api/v1/admin/inventory/{sku}/adjustments",
                "/api/v1/health/live",
                "/api/v1/health/ready",
            },
        )
        for path, operation in document["paths"].items():
            if path.endswith(("register", "login", "logout")):
                method = "post"
            elif path.endswith("/admin/products/{sku}"):
                method = "patch"
            elif path.endswith("/admin/inventory/{sku}/adjustments"):
                method = "post"
            else:
                method = "get"
            responses = operation[method]["responses"]
            if method in {"post", "patch"}:
                parameters = operation[method].get("parameters", [])
                self.assertIn(
                    ("header", "Origin", True),
                    [(p["in"], p["name"], p["required"]) for p in parameters],
                )
            if path.endswith("register"):
                self.assertEqual(set(responses), {"201", "403", "409", "422", "500", "503"})
            elif path.endswith("login"):
                self.assertEqual(
                    set(responses), {"200", "401", "403", "422", "429", "500", "503"}
                )
                self.assertIn("Set-Cookie", responses["200"]["headers"])
                self.assertIn("Retry-After", responses["429"]["headers"])
            elif path.endswith("logout"):
                self.assertEqual(set(responses), {"204", "403", "500", "503"})
                self.assertNotIn("content", responses["204"])
                self.assertIn("Set-Cookie", responses["204"]["headers"])
            elif path.endswith("/me"):
                self.assertEqual(set(responses), {"200", "401", "500", "503"})
            elif path.endswith("/admin/access-check"):
                self.assertEqual(set(responses), {"200", "401", "403", "500", "503"})
                self.assertEqual(
                    document["paths"][path]["get"]["security"], [{"SessionCookie": []}]
                )
            elif path.endswith("/admin/inventory/{sku}"):
                self.assertEqual(
                    set(responses), {"200", "401", "403", "404", "422", "500", "503"}
                )
                operation = document["paths"][path]["get"]
                self.assertEqual(operation["security"], [{"SessionCookie": []}])
                self.assertEqual(
                    {parameter["name"] for parameter in operation["parameters"]}, {"sku"}
                )
                self.assertEqual(
                    responses["200"]["content"]["application/json"]["schema"]["$ref"],
                    "#/components/schemas/AdminInventoryDetail",
                )
            elif path.endswith("/admin/inventory/{sku}/adjustments"):
                self.assertEqual(
                    set(responses), {"201", "401", "403", "404", "409", "422", "500", "503"}
                )
                operation = document["paths"][path]["post"]
                self.assertEqual(operation["security"], [{"SessionCookie": []}])
                self.assertEqual(
                    operation["requestBody"]["content"]["application/json"]["schema"]["$ref"],
                    "#/components/schemas/InventoryAdjustmentRequest",
                )
                self.assertEqual(
                    operation["responses"]["201"]["content"]["application/json"]["schema"]["$ref"],
                    "#/components/schemas/InventoryAdjustmentResult",
                )
                self.assertIn(
                    ("header", "Origin", True),
                    [(p["in"], p["name"], p["required"]) for p in operation["parameters"]],
                )
                self.assertIn(
                    ("header", "Idempotency-Key", True),
                    [(p["in"], p["name"], p["required"]) for p in operation["parameters"]],
                )
            elif path.endswith("/admin/products"):
                self.assertEqual(
                    set(responses), {"200", "401", "403", "422", "500", "503"}
                )
                operation = document["paths"][path]["get"]
                self.assertEqual(operation["security"], [{"SessionCookie": []}])
                self.assertEqual(
                    {parameter["name"] for parameter in operation["parameters"]},
                    {"page", "page_size"},
                )
                self.assertEqual(
                    responses["200"]["content"]["application/json"]["schema"]["$ref"],
                    "#/components/schemas/AdminProductPage",
                )
                create_operation = document["paths"][path]["post"]
                self.assertEqual(
                    set(create_operation["responses"]),
                    {"201", "401", "403", "409", "422", "500", "503"},
                )
                self.assertEqual(create_operation["security"], [{"SessionCookie": []}])
                self.assertEqual(
                    create_operation["requestBody"]["content"]["application/json"]["schema"]["$ref"],
                    "#/components/schemas/AdminProductDraftCreate",
                )
                self.assertIn(
                    ("header", "Origin", True),
                    [
                        (p["in"], p["name"], p["required"])
                        for p in create_operation.get("parameters", [])
                    ],
                )
            elif path.endswith("/admin/products/{sku}"):
                self.assertNotIn("delete", operation)
                self.assertEqual(
                    set(responses),
                    {"200", "401", "403", "404", "409", "422", "500", "503"},
                )
                self.assertEqual(operation["patch"]["security"], [{"SessionCookie": []}])
                self.assertEqual(
                    operation["patch"]["requestBody"]["content"]["application/json"]["schema"]["$ref"],
                    "#/components/schemas/AdminProductUpdate",
                )
                update_schema = document["components"]["schemas"]["AdminProductUpdate"]
                self.assertEqual(
                    set(update_schema["properties"]),
                    {"expected_version", "specifications", "price_vnd", "publish", "hide"},
                )
                self.assertEqual(update_schema["required"], ["expected_version"])
                self.assertFalse(update_schema["additionalProperties"])
            else:
                self.assertEqual(
                    set(responses),
                    {"200", "500", "503"} if path.endswith("ready") else {"200", "500"},
                )
            for status, description in responses.items():
                self.assertIn("X-Request-ID", description["headers"])
                if not status.startswith("2"):
                    schema = description["content"]["application/json"]["schema"]
                    self.assertEqual(schema["$ref"], "#/components/schemas/ErrorEnvelope")

    async def test_api_docs_are_available(self) -> None:
        response = await self.client.get("/docs")

        self.assertEqual(response.status_code, 200)
        self.assertIn("IntentShop API", response.text)

    async def test_auth_without_db_settings_validates_before_accessing_storage(self) -> None:
        credentials = {"email": "buyer@example.com", "password": "test-only"}
        with patch("app.database.load_database_settings", return_value={}):
            for path in ("/api/v1/auth/register", "/api/v1/auth/login"):
                invalid = await self.client.post(path, json={})
                self.assertEqual(invalid.status_code, 422)
                assert_error_envelope(self, invalid, "VALIDATION_ERROR")
                unavailable = await self.client.post(path, json=credentials)
                self.assertEqual(unavailable.status_code, 503)
                self.assertTrue(
                    assert_error_envelope(self, unavailable, "DEPENDENCY_UNAVAILABLE")["retryable"]
                )
                self.assertNotIn("set-cookie", unavailable.headers)

            for cookie in ("", "bad-cookie"):
                self.client.cookies.set(SESSION_COOKIE_NAME, cookie)
                self.assertEqual((await self.client.get("/api/v1/me")).status_code, 401)
                self.assertEqual((await self.client.post("/api/v1/auth/logout")).status_code, 204)
            self.client.cookies.set(SESSION_COOKIE_NAME, str(uuid4()))
            for method, path in (("GET", "/api/v1/me"), ("POST", "/api/v1/auth/logout")):
                failed = await self.client.request(method, path)
                self.assertEqual(failed.status_code, 503)
                assert_error_envelope(self, failed, "DEPENDENCY_UNAVAILABLE")
                self.assertNotIn("set-cookie", failed.headers)

    async def test_auth_invalid_text_returns_one_field_error_and_never_opens_storage(self) -> None:
        cases = (
            ("not-an-email", "test-only", "/email"),
            ("buyer@-.invalid", "test-only", "/email"),
            ("Buyer <buyer@example.com>", "test-only", "/email"),
            ("buyer@example.com", "PRIVATE-\ud800", "/password"),
        )
        with patch("app.database.get_session_factory") as factory:
            for path in ("/api/v1/auth/register", "/api/v1/auth/login"):
                for email, password, field in cases:
                    with self.subTest(path=path, field=field):
                        response = await self.client.post(
                            path,
                            content=json.dumps({"email": email, "password": password}),
                            headers={"Content-Type": "application/json"},
                        )
                        self.assertEqual(response.status_code, 422)
                        error = assert_error_envelope(self, response, "VALIDATION_ERROR")
                        self.assertEqual(
                            error["fields"], [{"path": field, "code": "INVALID_FIELD"}]
                        )
                        self.assertNotIn("PRIVATE-", response.text + self.log_stream.getvalue())
                        self.assertNotIn("set-cookie", response.headers)
            factory.assert_not_called()


class RegistrationRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.log_stream = io.StringIO()
        self.app = create_app(logger=create_access_logger(self.log_stream))
        self.engine = create_engine(
            "sqlite+pysqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        def register_sqlite_functions(connection, _record) -> None:
            connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
            connection.create_function(
                "statement_timestamp",
                0,
                lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f"),
            )

        event.listen(self.engine, "connect", register_sqlite_functions)
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, class_=Session, expire_on_commit=False)

        self.enterContext(patch("app.database.get_session_factory", return_value=self.factory))
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
            headers={"origin": "http://testserver"},
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.engine.dispose()

    def seed_admin_products(self, count: int = 5) -> tuple[UUID, UUID]:
        """Create a buyer, admin and ordered catalog rows for route regression tests."""
        buyer_id, admin_id = uuid4(), uuid4()
        buyer_session_id, admin_session_id = uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        category_id = uuid4()
        accessory_category_id = uuid4()
        with self.factory() as session:
            session.add_all(
                [
                    User(id=buyer_id, email="be016-buyer@example.com", role="buyer"),
                    User(id=admin_id, email="be016-admin@example.com", role="admin"),
                    UserSession(
                        id=buyer_session_id,
                        user_id=buyer_id,
                        expires_at=now + timedelta(hours=1),
                    ),
                    UserSession(
                        id=admin_session_id,
                        user_id=admin_id,
                        expires_at=now + timedelta(hours=1),
                    ),
                    Category(id=category_id, code="laptop"),
                    Category(id=accessory_category_id, code="mouse"),
                ]
            )
            for index in range(count):
                product_id = uuid4()
                session.add(
                    Product(
                        id=product_id,
                        category_id=(accessory_category_id if index == 0 else category_id),
                        sku=f"BE016-{index:02d}",
                        name=f"Product {index}",
                        price_vnd=1_000_000 + index,
                        active=index % 2 == 0,
                        version=1,
                        source="BE-016 test fixture",
                        is_synthetic=True,
                        requires_port="USB-C" if index == 0 else None,
                    )
                )
                if index == 1:
                    session.add(
                        LaptopSpec(
                            product_id=product_id,
                            ram_gb=16,
                            ssd_gb=512,
                            gpu_type="integrated",
                            weight_g=1500,
                            vram_gb=0,
                            ports=["USB-C"],
                        )
                    )
            session.commit()
        return buyer_session_id, admin_session_id

    async def test_be016_lists_hidden_products_with_stable_pagination_for_admin(self) -> None:
        _buyer_session_id, admin_session_id = self.seed_admin_products(count=5)
        path = "/api/v1/admin/products"
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))

        first = await self.client.get(path, params={"page": 1, "page_size": 2})
        second = await self.client.get(path, params={"page": 2, "page_size": 2})

        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.headers["cache-control"], "no-store")
        self.assertEqual(first.json()["total"], 5)
        self.assertEqual([item["sku"] for item in first.json()["items"]], ["BE016-00", "BE016-01"])
        self.assertTrue(first.json()["items"][0]["active"])
        self.assertIsNone(first.json()["items"][0]["specifications"])
        self.assertEqual(first.json()["items"][0]["category_code"], "mouse")
        self.assertEqual(first.json()["items"][0]["requires_port"], "USB-C")
        self.assertEqual(first.json()["items"][0]["source"], "BE-016 test fixture")
        self.assertTrue(first.json()["items"][0]["is_synthetic"])
        hidden = first.json()["items"][1]
        self.assertFalse(hidden["active"])
        self.assertEqual(hidden["specifications"]["ram_gb"], 16)
        self.assertEqual(hidden["specifications"]["ports"], ["USB-C"])
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual([item["sku"] for item in second.json()["items"]], ["BE016-02", "BE016-03"])
        self.assertEqual(second.json()["page"], 2)
        self.assertEqual(second.json()["page_size"], 2)

        out_of_range = await self.client.get(path, params={"page": 9, "page_size": 2})
        self.assertEqual(out_of_range.status_code, 200)
        self.assertEqual(out_of_range.json(), {"page": 9, "page_size": 2, "total": 5, "items": []})

    async def test_be016_requires_database_backed_admin_session(self) -> None:
        buyer_session_id, admin_session_id = self.seed_admin_products(count=1)
        path = "/api/v1/admin/products"

        guest = await self.client.get(path)
        self.assertEqual(guest.status_code, 401)
        assert_error_envelope(self, guest, "UNAUTHENTICATED")

        buyer = await self.client.get(
            path,
            headers={
                "cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}",
                "x-user-role": "admin",
            },
        )
        self.assertEqual(buyer.status_code, 403)
        assert_error_envelope(self, buyer, "FORBIDDEN")

        admin = await self.client.get(
            path, headers={"cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"}
        )
        self.assertEqual(admin.status_code, 200)
        self.assertEqual(admin.json()["total"], 1)

    async def test_be016_rejects_invalid_pagination_before_querying_products(self) -> None:
        _buyer_session_id, admin_session_id = self.seed_admin_products(count=1)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))
        for params in (
            {"page": 0},
            {"page": 1_000_001},
            {"page_size": 0},
            {"page_size": 101},
            {"page": "abc"},
        ):
            with self.subTest(params=params):
                response = await self.client.get("/api/v1/admin/products", params=params)
                self.assertEqual(response.status_code, 422)
                error = assert_error_envelope(self, response, "VALIDATION_ERROR")
                self.assertTrue(error["fields"])

    async def test_be016_returns_safe_database_unavailable_envelope(self) -> None:
        _buyer_session_id, admin_session_id = self.seed_admin_products(count=1)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))
        with patch("app.api.v1.admin_products.get_db", side_effect=OperationalError("select", {}, RuntimeError("private"))):
            response = await self.client.get("/api/v1/admin/products")

        self.assertEqual(response.status_code, 503)
        assert_error_envelope(self, response, "DATABASE_UNAVAILABLE")
        self.assertNotIn("private", response.text + self.log_stream.getvalue())

    async def test_be017_creates_hidden_laptop_draft_and_duplicate_sku_is_atomic(self) -> None:
        _buyer_session_id, admin_session_id = self.seed_admin_products(count=1)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))
        payload = {
            "sku": "BE017-DRAFT-01",
            "name": "Draft laptop",
            "category_code": "laptop",
            "specifications": {
                "ram_gb": 16,
                "ssd_gb": 512,
                "gpu_type": "integrated",
                "vram_gb": 0,
                "weight_g": 1500,
                "ports": ["USB-C"],
            },
        }

        created = await self.client.post("/api/v1/admin/products", json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.headers["cache-control"], "no-store")
        self.assertEqual(created.json()["sku"], payload["sku"])
        self.assertFalse(created.json()["active"])
        self.assertEqual(created.json()["price_vnd"], 0)
        self.assertEqual(created.json()["version"], 1)
        self.assertEqual(created.json()["source"], "Admin draft")
        self.assertTrue(created.json()["is_synthetic"])
        self.assertEqual(created.json()["specifications"]["ram_gb"], 16)

        duplicate = await self.client.post("/api/v1/admin/products", json=payload)
        self.assertEqual(duplicate.status_code, 409)
        assert_error_envelope(self, duplicate, "SKU_EXISTS")
        with self.factory() as session:
            product_id = UUID(created.json()["id"])
            stored = session.get(Product, product_id)
            self.assertIsNotNone(stored)
            assert stored is not None
            self.assertFalse(stored.active)
            self.assertEqual(stored.price_vnd, 0)
            self.assertEqual(
                session.scalar(select(func.count()).select_from(Product).where(Product.sku == payload["sku"])),
                1,
            )
            self.assertIsNotNone(session.get(LaptopSpec, product_id))
            self.assertIsNone(session.get(Inventory, product_id))

        listed = await self.client.get("/api/v1/admin/products")
        self.assertEqual(listed.status_code, 200)
        created_row = next(
            item for item in listed.json()["items"] if item["sku"] == payload["sku"]
        )
        self.assertFalse(created_row["active"])
        self.assertEqual(created_row["specifications"]["ssd_gb"], 512)

    async def test_be017_denies_guest_and_buyer_without_creating_products(self) -> None:
        buyer_session_id, _admin_session_id = self.seed_admin_products(count=1)
        payload = {
            "sku": "BE017-DENIED-01",
            "name": "Denied draft",
            "category_code": "laptop",
            "specifications": {"ram_gb": 16},
        }

        guest = await self.client.post("/api/v1/admin/products", json=payload)
        self.assertEqual(guest.status_code, 401)
        assert_error_envelope(self, guest, "UNAUTHENTICATED")
        buyer = await self.client.post(
            "/api/v1/admin/products",
            json=payload,
            headers={
                "cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}",
                "x-user-role": "admin",
            },
        )
        self.assertEqual(buyer.status_code, 403)
        assert_error_envelope(self, buyer, "FORBIDDEN")
        with self.factory() as session:
            self.assertEqual(
                session.scalar(
                    select(func.count()).select_from(Product).where(Product.sku == payload["sku"])
                ),
                0,
            )

    async def test_be017_rejects_invalid_or_incompatible_draft_fields(self) -> None:
        _buyer_session_id, admin_session_id = self.seed_admin_products(count=1)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))
        base = {"sku": "BE017-INVALID", "name": "Invalid draft", "category_code": "laptop"}
        cases = (
            {**base, "active": True, "specifications": {"ram_gb": 16}},
            base,
            {**base, "category_code": "unknown", "specifications": None},
            {**base, "category_code": "mouse", "specifications": {"ram_gb": 16}},
            {**base, "specifications": {"ram_gb": 0}},
            {**base, "specifications": {"gpu_type": "integrated", "vram_gb": 1}},
            {**base, "specifications": {"ports": ["USB-C", "USB-C"]}},
        )
        for index, payload in enumerate(cases):
            with self.subTest(index=index):
                response = await self.client.post("/api/v1/admin/products", json=payload)
                self.assertEqual(response.status_code, 422)
                assert_error_envelope(self, response, "VALIDATION_ERROR")
        with self.factory() as session:
            self.assertEqual(
                session.scalar(
                    select(func.count()).select_from(Product).where(Product.sku == "BE017-INVALID")
                ),
                0,
            )

    async def test_be017_rejects_unaddressable_skus_and_invalid_db_values(self) -> None:
        _, admin = self.seed_admin_products(count=0)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin))
        path = "/api/v1/admin/products"
        draft = {
            "sku": "DRAFT",
            "name": "Test laptop",
            "category_code": "laptop",
            "specifications": {"ram_gb": 16},
        }
        for invalid in (
            {"sku": "A/B"},
            {"sku": "."},
            {"sku": ".."},
            {"source": " V3 Appendix C ", "is_synthetic": False},
            {"is_synthetic": "false"},
            {"specifications": {"ram_gb": True}},
            {"specifications": {"ssd_gb": 2**31}},
            {"specifications": {"weight_g": 2**65}},
            {"specifications": {"vram_gb": 1.0}},
        ):
            with self.subTest(invalid=invalid):
                response = await self.client.post(path, json={**draft, **invalid})
                self.assertEqual(response.status_code, 422, response.text)
                assert_error_envelope(self, response, "VALIDATION_ERROR")
        empty = await self.client.get(path)
        self.assertEqual(empty.json(), {"page": 1, "page_size": 20, "total": 0, "items": []})

    async def test_be018_updates_specs_once_and_rejects_stale_or_unauthorized_writes(self) -> None:
        buyer_session_id, admin_session_id = self.seed_admin_products(count=2)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))
        path = "/api/v1/admin/products/BE016-01"
        first_payload = {
            "expected_version": 1,
            "specifications": {
                "ram_gb": 32,
                "ssd_gb": 1024,
                "gpu_type": "discrete",
                "vram_gb": 8,
                "weight_g": 1700,
                "ports": ["USB-A", "USB-C"],
            },
        }
        changed = await self.client.patch(path, json=first_payload)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.headers["cache-control"], "no-store")
        self.assertEqual(changed.json()["version"], 2)
        self.assertEqual(changed.json()["specifications"]["ram_gb"], 32)
        self.assertEqual(changed.json()["specifications"]["ports"], ["USB-A", "USB-C"])

        stale = await self.client.patch(
            path,
            json={
                "expected_version": 1,
                "specifications": {"ram_gb": 64, "gpu_type": "integrated", "vram_gb": 0},
            },
        )
        self.assertEqual(stale.status_code, 409)
        assert_error_envelope(self, stale, "VERSION_CONFLICT")

        self.client.cookies.clear()
        guest = await self.client.patch(path, json=first_payload)
        self.assertEqual(guest.status_code, 401)
        assert_error_envelope(self, guest, "UNAUTHENTICATED")
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))

        buyer = await self.client.patch(
            path,
            json=first_payload,
            headers={
                "cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}",
                "x-user-role": "admin",
            },
        )
        self.assertEqual(buyer.status_code, 403)
        assert_error_envelope(self, buyer, "FORBIDDEN")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver"
        ) as cross_origin:
            rejected_origin = await cross_origin.patch(
                path,
                json={
                    "expected_version": 2,
                    "specifications": {"ram_gb": 64},
                },
                headers={
                    "cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}",
                    "origin": "https://attacker.example",
                },
            )
        self.assertEqual(rejected_origin.status_code, 403)
        assert_error_envelope(self, rejected_origin, "CSRF_VALIDATION_FAILED")

        missing = await self.client.patch(
            "/api/v1/admin/products/NO-SUCH-SKU",
            json={"expected_version": 1, "specifications": {"ram_gb": 8}},
        )
        self.assertEqual(missing.status_code, 404)
        wrong_category = await self.client.patch(
            "/api/v1/admin/products/BE016-00",
            json={"expected_version": 1, "specifications": {"ram_gb": 8}},
        )
        self.assertEqual(wrong_category.status_code, 422)
        invalid_version = await self.client.patch(
            path, json={"expected_version": 0, "specifications": {"ram_gb": 8}}
        )
        self.assertEqual(invalid_version.status_code, 422)

        with self.factory() as session:
            product = session.scalar(select(Product).where(Product.sku == "BE016-01"))
            self.assertIsNotNone(product)
            assert product is not None
            self.assertEqual(product.version, 2)
            specs = session.get(LaptopSpec, product.id)
            self.assertIsNotNone(specs)
            assert specs is not None
            self.assertEqual((specs.ram_gb, specs.ssd_gb, specs.vram_gb), (32, 1024, 8))

    async def test_be019_publish_requires_positive_price_and_a_real_product_type(self) -> None:
        buyer_session_id, admin_session_id = self.seed_admin_products(count=1)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))
        created = await self.client.post(
            "/api/v1/admin/products",
            json={
                "sku": "BE019-PUBLISH-01",
                "name": "Publish check laptop",
                "category_code": "laptop",
                "specifications": {"ram_gb": 16},
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        path = "/api/v1/admin/products/BE019-PUBLISH-01"

        no_price = await self.client.patch(
            path, json={"expected_version": 1, "publish": True}
        )
        self.assertEqual(no_price.status_code, 422)
        assert_error_envelope(self, no_price, "PUBLISH_REQUIREMENTS_FAILED")
        zero_price = await self.client.patch(
            path,
            json={"expected_version": 1, "price_vnd": 0, "publish": True},
        )
        self.assertEqual(zero_price.status_code, 422)
        assert_error_envelope(self, zero_price, "PUBLISH_REQUIREMENTS_FAILED")

        missing_category_id, missing_type_id = uuid4(), uuid4()
        with self.factory() as session:
            session.add(Category(id=missing_category_id, code=""))
            session.add(
                Product(
                    id=missing_type_id,
                    category_id=missing_category_id,
                    sku="BE019-NO-TYPE",
                    name="Product without a type",
                    price_vnd=0,
                    active=False,
                    version=1,
                    source="BE-019 test fixture",
                    is_synthetic=True,
                )
            )
            session.commit()
        missing_type = await self.client.patch(
            "/api/v1/admin/products/BE019-NO-TYPE",
            json={"expected_version": 1, "price_vnd": 15_000_000, "publish": True},
        )
        self.assertEqual(missing_type.status_code, 422)
        assert_error_envelope(self, missing_type, "PUBLISH_REQUIREMENTS_FAILED")

        published = await self.client.patch(
            path,
            json={"expected_version": 1, "price_vnd": 15_000_000, "publish": True},
        )
        self.assertEqual(published.status_code, 200, published.text)
        self.assertTrue(published.json()["active"])
        self.assertEqual(published.json()["price_vnd"], 15_000_000)
        self.assertEqual(published.json()["version"], 2)

        listed = await self.client.get("/api/v1/admin/products")
        self.assertEqual(listed.status_code, 200)
        published_row = next(
            item for item in listed.json()["items"] if item["sku"] == "BE019-PUBLISH-01"
        )
        self.assertTrue(published_row["active"])
        self.assertEqual(published_row["price_vnd"], 15_000_000)

        buyer = await self.client.patch(
            path,
            json={"expected_version": 2, "price_vnd": 16_000_000, "publish": True},
            headers={
                "cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}",
                "x-user-role": "admin",
            },
        )
        self.assertEqual(buyer.status_code, 403)
        assert_error_envelope(self, buyer, "FORBIDDEN")
        buyer_list = await self.client.get(
            "/api/v1/admin/products",
            headers={"cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}"},
        )
        self.assertEqual(buyer_list.status_code, 403)

        with self.factory() as session:
            valid_product = session.scalar(
                select(Product).where(Product.sku == "BE019-PUBLISH-01")
            )
            invalid_product = session.scalar(
                select(Product).where(Product.sku == "BE019-NO-TYPE")
            )
            assert valid_product is not None and invalid_product is not None
            self.assertEqual(
                (valid_product.active, valid_product.price_vnd, valid_product.version),
                (True, 15_000_000, 2),
            )
            self.assertEqual(
                (invalid_product.active, invalid_product.price_vnd, invalid_product.version),
                (False, 0, 1),
            )

    async def test_be018_to_be020_reject_type_coercion_without_mutation(self) -> None:
        _, admin = self.seed_admin_products(count=2)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin))
        path = "/api/v1/admin/products"
        before = (await self.client.get(path)).json()
        for invalid in (
            {"price_vnd": True, "publish": True},
            {"price_vnd": "3000000"},
            {"price_vnd": 1.0},
            {"price_vnd": 2**63},
            {"expected_version": True, "publish": True},
            {"expected_version": "1", "publish": True},
            {"publish": 1},
            {"hide": 1},
            {"hide": True, "publish": True},
            {"hide": True, "specifications": {"ram_gb": 8}},
            {"specifications": {"ram_gb": 2**31}},
            {"specifications": {"ssd_gb": True}},
            {"specifications": {"weight_g": "1000"}},
            {"specifications": {"vram_gb": 2**31}},
        ):
            with self.subTest(invalid=invalid):
                response = await self.client.patch(
                    f"{path}/BE016-01", json={"expected_version": 1, **invalid}
                )
                self.assertEqual(response.status_code, 422, response.text)
                assert_error_envelope(self, response, "VALIDATION_ERROR")
        self.assertEqual((await self.client.get(path)).json(), before)

    async def test_be018_rolls_back_parent_if_writing_specs_fails_then_recovers(self) -> None:
        _, admin = self.seed_admin_products(count=2)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin))
        path = "/api/v1/admin/products"
        before = (await self.client.get(path)).json()
        changes = {
            "expected_version": 1,
            "price_vnd": 12_000_000,
            "publish": True,
            "specifications": {"ram_gb": 32},
        }

        def fail_specs_write(connection, cursor, statement, parameters, context, many):
            if statement.startswith("UPDATE laptop_specs"):
                raise OperationalError(statement, parameters, RuntimeError("private-details"))

        event.listen(self.engine, "before_cursor_execute", fail_specs_write)
        try:
            failed = await self.client.patch(f"{path}/BE016-01", json=changes)
        finally:
            event.remove(self.engine, "before_cursor_execute", fail_specs_write)
        self.assertEqual(failed.status_code, 503, failed.text)
        self.assertTrue(assert_error_envelope(self, failed, "DATABASE_UNAVAILABLE")["retryable"])
        self.assertNotIn("private-details", failed.text + self.log_stream.getvalue())
        self.assertEqual((await self.client.get(path)).json(), before)
        saved = await self.client.patch(f"{path}/BE016-01", json=changes)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["active"])
        self.assertEqual(saved.json()["version"], 2)
        self.assertEqual(saved.json()["price_vnd"], changes["price_vnd"])
        self.assertEqual(saved.json()["specifications"]["ram_gb"], 32)
        self.assertIsNone(saved.json()["specifications"]["ssd_gb"])

    async def test_be019_republish_with_zero_price_does_not_change_specs_or_version(self) -> None:
        _, admin = self.seed_admin_products(count=2)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin))
        path = "/api/v1/admin/products"
        sku = f"{path}/BE016-01"
        published = await self.client.patch(sku, json={"expected_version": 1, "publish": True})
        self.assertEqual(published.status_code, 200)
        rejected = await self.client.patch(
            sku,
            json={
                "expected_version": 2,
                "price_vnd": 0,
                "publish": True,
                "specifications": {"ram_gb": 32},
            },
        )
        self.assertEqual(rejected.status_code, 422)
        assert_error_envelope(self, rejected, "PUBLISH_REQUIREMENTS_FAILED")
        self.assertEqual((await self.client.get(path)).json()["items"][1], published.json())

    async def test_be020_hides_product_and_preserves_admin_and_stock_history(self) -> None:
        buyer_session_id, admin_session_id = self.seed_admin_products(count=1)
        path = "/api/v1/admin/products/BE016-00"
        with self.factory() as session:
            product = session.scalar(select(Product).where(Product.sku == "BE016-00"))
            self.assertIsNotNone(product)
            assert product is not None
            product_id = product.id
            session.add_all(
                [
                    Inventory(product_id=product_id, stock=7, version=1),
                    StockMovement(
                        product_id=product_id,
                        delta=7,
                        movement_type="adjustment",
                        reason="BE-020 retained history fixture",
                        operation_key="BE020-HIDE-HISTORY-01",
                    ),
                ]
            )
            session.commit()

        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))
        malformed = await self.client.patch(path, json={"expected_version": 1, "hide": False})
        self.assertEqual(malformed.status_code, 422)
        assert_error_envelope(self, malformed, "VALIDATION_ERROR")
        combined = await self.client.patch(
            path,
            json={"expected_version": 1, "hide": True, "price_vnd": 2_000_000},
        )
        self.assertEqual(combined.status_code, 422)
        assert_error_envelope(self, combined, "VALIDATION_ERROR")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver"
        ) as cross_origin:
            rejected_origin = await cross_origin.patch(
                path,
                json={"expected_version": 1, "hide": True},
                headers={
                    "cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}",
                    "origin": "https://attacker.example",
                },
            )
        self.assertEqual(rejected_origin.status_code, 403)
        assert_error_envelope(self, rejected_origin, "CSRF_VALIDATION_FAILED")

        buyer_hide = await self.client.patch(
            path,
            json={"expected_version": 1, "hide": True},
            headers={"cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}"},
        )
        self.assertEqual(buyer_hide.status_code, 403)
        assert_error_envelope(self, buyer_hide, "FORBIDDEN")
        buyer_list = await self.client.get(
            "/api/v1/admin/products",
            headers={"cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}"},
        )
        self.assertEqual(buyer_list.status_code, 403)

        hidden = await self.client.patch(
            path, json={"expected_version": 1, "hide": True}
        )
        self.assertEqual(hidden.status_code, 200, hidden.text)
        self.assertEqual(hidden.headers["cache-control"], "no-store")
        self.assertEqual(hidden.json()["sku"], "BE016-00")
        self.assertFalse(hidden.json()["active"])
        self.assertEqual(hidden.json()["version"], 2)

        stale_hide = await self.client.patch(
            path, json={"expected_version": 1, "hide": True}
        )
        self.assertEqual(stale_hide.status_code, 409)
        assert_error_envelope(self, stale_hide, "VERSION_CONFLICT")

        admin_list = await self.client.get("/api/v1/admin/products")
        self.assertEqual(admin_list.status_code, 200, admin_list.text)
        retained = next(item for item in admin_list.json()["items"] if item["sku"] == "BE016-00")
        self.assertFalse(retained["active"])
        self.assertEqual(retained["version"], 2)
        with self.factory() as session:
            product = session.get(Product, product_id)
            inventory = session.get(Inventory, product_id)
            movement = session.scalar(
                select(StockMovement).where(
                    StockMovement.operation_key == "BE020-HIDE-HISTORY-01"
                )
            )
            assert product is not None and inventory is not None and movement is not None
            self.assertEqual((product.sku, product.active, product.version), ("BE016-00", False, 2))
            self.assertEqual((inventory.stock, inventory.version), (7, 1))
            self.assertEqual((movement.delta, movement.reason), (7, "BE-020 retained history fixture"))

    async def test_be020_draft_publish_hide_and_republish_same_sku(self) -> None:
        buyer, admin = self.seed_admin_products(count=1)
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin))
        path = "/api/v1/admin/products"
        sku = "Máy #01"
        draft = {
            "sku": sku,
            "name": "Laptop",
            "category_code": "laptop",
            "specifications": {"ram_gb": 16, "weight_g": None, "ports": []},
        }
        created = await self.client.post(path, json=draft)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertIsNone(created.json()["specifications"]["weight_g"])
        self.assertEqual(created.json()["specifications"]["ports"], [])
        item = f"{path}/Máy%20%2301"
        invalid = await self.client.patch(
            f"{path}/SKU%00", json={"expected_version": 1, "hide": True}
        )
        self.assertEqual(invalid.status_code, 422)
        published = await self.client.patch(
            item, json={"expected_version": 1, "price_vnd": 15_000_000, "publish": True}
        )
        self.assertEqual(published.status_code, 200, published.text)
        hidden = await self.client.patch(item, json={"expected_version": 2, "hide": True})
        self.assertEqual(hidden.status_code, 200, hidden.text)
        self.assertFalse(hidden.json()["active"])
        self.assertEqual(hidden.json()["version"], 3)
        self.assertEqual((await self.client.delete(item)).status_code, 405)
        duplicate = await self.client.post(path, json=draft)
        self.assertEqual(duplicate.status_code, 409)
        assert_error_envelope(self, duplicate, "SKU_EXISTS")
        listed = await self.client.get(path, params={"page": 2, "page_size": 1})
        self.assertEqual(listed.json()["items"], [hidden.json()])
        denied = await self.client.get(
            path, headers={"cookie": f"{SESSION_COOKIE_NAME}={buyer}"}
        )
        self.assertEqual(denied.status_code, 403)
        self.assertNotIn(sku, denied.text)
        restored = await self.client.patch(item, json={"expected_version": 3, "publish": True})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertTrue(restored.json()["active"])
        self.assertEqual(restored.json()["version"], 4)
        for row in (hidden.json(), restored.json()):
            self.assertEqual(row["id"], created.json()["id"])
            self.assertEqual(row["price_vnd"], 15_000_000)
            self.assertEqual(row["specifications"], created.json()["specifications"])

    async def test_be021_reads_inventory_and_ledger_and_rejects_unknown_sku(self) -> None:
        buyer, admin = self.seed_admin_products(count=1)
        with self.factory() as session:
            product = session.scalar(select(Product).where(Product.sku == "BE016-00"))
            self.assertIsNotNone(product)
            assert product is not None
            product.active = False
            product_id = product.id
            now = datetime.now(timezone.utc)
            session.add_all(
                [
                    Inventory(product_id=product_id, stock=3, version=1),
                    StockMovement(
                        product_id=product_id,
                        delta=5,
                        movement_type="adjustment",
                        reason="BE-021 opening stock",
                        operation_key="BE021-OPENING-01",
                        created_at=now - timedelta(minutes=1),
                    ),
                    StockMovement(
                        product_id=product_id,
                        delta=-2,
                        movement_type="adjustment",
                        reason="BE-021 correction",
                        operation_key="BE021-ADJUSTMENT-02",
                        created_at=now,
                    ),
                ]
            )
            session.commit()

        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin))
        path = "/api/v1/admin/inventory/BE016-00"
        unknown = await self.client.get("/api/v1/admin/inventory/NO-SUCH-SKU")
        self.assertEqual(unknown.status_code, 404)
        assert_error_envelope(self, unknown, "NOT_FOUND")

        detail = await self.client.get(path)
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.headers["cache-control"], "no-store")
        body = detail.json()
        self.assertEqual(body["product_id"], str(product_id))
        self.assertEqual(body["sku"], "BE016-00")
        self.assertEqual((body["stock"], body["inventory_version"], body["ledger_total"]), (3, 1, 3))
        self.assertEqual([movement["delta"] for movement in body["movements"]], [5, -2])
        self.assertEqual(
            [movement["operation_key"] for movement in body["movements"]],
            ["BE021-OPENING-01", "BE021-ADJUSTMENT-02"],
        )
        self.assertEqual(
            [movement["reason"] for movement in body["movements"]],
            ["BE-021 opening stock", "BE-021 correction"],
        )

        draft = await self.client.post(
            "/api/v1/admin/products",
            json={
                "sku": "BE021-DRAFT",
                "name": "BE-021 draft",
                "category_code": "laptop",
                "specifications": {"ram_gb": 16},
            },
        )
        self.assertEqual(draft.status_code, 201, draft.text)
        draft_detail = await self.client.get("/api/v1/admin/inventory/BE021-DRAFT")
        self.assertEqual(draft_detail.status_code, 200, draft_detail.text)
        self.assertEqual(draft_detail.json()["sku"], "BE021-DRAFT")
        self.assertIsNone(draft_detail.json()["stock"])
        self.assertIsNone(draft_detail.json()["inventory_version"])
        self.assertEqual(draft_detail.json()["ledger_total"], 0)
        self.assertEqual(draft_detail.json()["movements"], [])

        self.client.cookies.clear()
        guest = await self.client.get(path)
        self.assertEqual(guest.status_code, 401)
        assert_error_envelope(self, guest, "UNAUTHENTICATED")
        buyer_detail = await self.client.get(
            path, headers={"cookie": f"{SESSION_COOKIE_NAME}={buyer}"}
        )
        self.assertEqual(buyer_detail.status_code, 403)
        assert_error_envelope(self, buyer_detail, "FORBIDDEN")

        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin))
        with patch(
            "app.api.v1.admin_inventory.get_db",
            side_effect=OperationalError("select inventory", {}, Exception("private-db-detail")),
        ):
            unavailable = await self.client.get(path)
        self.assertEqual(unavailable.status_code, 503)
        assert_error_envelope(self, unavailable, "DATABASE_UNAVAILABLE")
        self.assertNotIn("private-db-detail", unavailable.text)

    async def test_be022_rejects_missing_or_blank_adjustment_reason_without_changing_stock(
        self,
    ) -> None:
        _, admin = self.seed_admin_products(count=1)
        with self.factory() as session:
            product = session.scalar(select(Product).where(Product.sku == "BE016-00"))
            self.assertIsNotNone(product)
            assert product is not None
            product_id = product.id
            session.add(Inventory(product_id=product_id, stock=4, version=1))
            session.commit()

        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin))
        path = "/api/v1/admin/inventory/BE016-00/adjustments"
        headers = {"Idempotency-Key": "BE022-UNIT-ADJUST-01"}
        invalid_requests = (
            {"delta": 2, "expected_version": 1},
            {"delta": 2, "reason": "  \t ", "expected_version": 1},
            {"delta": 2, "reason": "bad\x00reason", "expected_version": 1},
            {"delta": 0, "reason": "zero delta", "expected_version": 1},
            {"delta": True, "reason": "test reason", "expected_version": 1},
            {
                "delta": 2,
                "reason": "forged actor must be rejected",
                "expected_version": 1,
                "actor_user_id": str(uuid4()),
            },
        )
        for payload in invalid_requests:
            with self.subTest(payload=payload):
                rejected = await self.client.post(path, json=payload, headers=headers)
                self.assertEqual(rejected.status_code, 422)
                assert_error_envelope(self, rejected, "VALIDATION_ERROR")
                self.assertEqual(rejected.headers["cache-control"], "no-store")

        missing_key = await self.client.post(
            path,
            json={"delta": 2, "reason": "restock", "expected_version": 1},
        )
        self.assertEqual(missing_key.status_code, 422)
        assert_error_envelope(self, missing_key, "VALIDATION_ERROR")

        with self.factory() as session:
            inventory = session.get(Inventory, product_id)
            self.assertIsNotNone(inventory)
            assert inventory is not None
            self.assertEqual((inventory.stock, inventory.version), (4, 1))
            self.assertEqual(
                session.scalar(
                    select(func.count()).select_from(StockMovement).where(
                        StockMovement.product_id == product_id
                    )
                ),
                0,
            )

    async def test_registration_persists_only_a_hash_and_returns_public_fields(self) -> None:
        password = "REGISTRATION-RAW-PASSWORD-SENTINEL"
        response = await self.client.post(
            "/api/v1/auth/register",
            json={"email": " Buyer@example.com ", "password": password},
        )

        self.assertEqual(response.status_code, 201, self.log_stream.getvalue())
        self.assertEqual(response.headers["cache-control"], "no-store")
        body = response.json()
        self.assertEqual(set(body), {"id", "email", "role", "created_at"})
        self.assertEqual(body["email"], "Buyer@example.com")
        self.assertEqual(body["role"], "buyer")
        self.assertNotIn(password, response.text + self.log_stream.getvalue())

        with self.factory() as session:
            user = session.scalar(select(User).where(User.email_normalized == "buyer@example.com"))
            self.assertIsNotNone(user)
            assert user is not None
            self.assertNotEqual(user.password_hash, password)
            self.assertIsNotNone(user.password_hash)
            assert user.password_hash is not None
            self.assertTrue(user.password_hash.startswith("$argon2id$"))
            self.assertTrue(PasswordHasher().verify(user.password_hash, password))
            self.assertEqual(user.role, "buyer")

        duplicate = await self.client.post(
            "/api/v1/auth/register",
            json={"email": "BUYER@example.com", "password": "different-secret"},
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertFalse(assert_error_envelope(self, duplicate, "EMAIL_EXISTS")["retryable"])
        self.assertNotIn("different-secret", duplicate.text + self.log_stream.getvalue())
        with self.factory() as session:
            stored_user = session.scalar(
                select(User).where(User.email_normalized == "buyer@example.com")
            )
            self.assertIsNotNone(stored_user)
            assert stored_user is not None
            self.assertEqual(stored_user.email, "Buyer@example.com")
            self.assertEqual(session.scalar(select(func.count()).select_from(User)), 1)

    async def test_invalid_registration_is_rejected_before_writing(self) -> None:
        cases = (
            ({"email": "not-an-email", "password": "valid-password"}, "/email"),
            ({"email": "buyer@example.com", "password": " \t\r\n "}, "/password"),
            (
                {"email": "buyer@example.com", "password": "valid-password", "role": "admin"},
                "/",
            ),
        )
        for payload, field_path in cases:
            with self.subTest(field_path=field_path):
                response = await self.client.post("/api/v1/auth/register", json=payload)
                self.assertEqual(response.status_code, 422)
                error = assert_error_envelope(self, response, "VALIDATION_ERROR")
                self.assertIn(field_path, {field["path"] for field in error["fields"]})

        with self.factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(User)), 0)

    async def test_be015_registration_cannot_assign_or_escalate_role(self) -> None:
        email = "be015-role-override@example.com"
        password = "BE015-REGISTRATION-SECRET"
        attempted_fields = (
            {"role": "admin"},
            {"role": "buyer"},
            {"is_admin": True},
            {"permissions": ["admin"]},
            {"ROLE": "admin"},
        )
        for extra in attempted_fields:
            with (
                self.subTest(extra=extra),
                patch("app.api.v1.auth.get_db") as database,
                patch("app.api.v1.auth.password_hasher") as hasher,
            ):
                response = await self.client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": password, **extra},
                )
                database.assert_not_called()
                hasher.hash.assert_not_called()
                self.assertEqual(response.status_code, 422)
                error = assert_error_envelope(self, response, "VALIDATION_ERROR")
                self.assertEqual(error["fields"], [{"path": "/", "code": "INVALID_FIELD"}])
                self.assertNotIn("set-cookie", response.headers)
                for private in (email, password):
                    self.assertNotIn(private, response.text + self.log_stream.getvalue())
                with self.factory() as session:
                    self.assertEqual(session.scalar(select(func.count()).select_from(User)), 0)
                    self.assertEqual(
                        session.scalar(select(func.count()).select_from(UserSession)), 0
                    )

        registered = await self.client.post(
            "/api/v1/auth/register?role=admin",
            headers={"x-user-role": "admin"},
            json={"email": email, "password": password},
        )
        self.assertEqual(registered.status_code, 201, registered.text)
        self.assertEqual(registered.json()["role"], "buyer")
        with self.factory() as session:
            user = session.scalar(select(User).where(User.id == UUID(registered.json()["id"])))
            self.assertIsNotNone(user)
            assert user is not None
            self.assertEqual(user.role, "buyer")
            self.assertEqual(session.scalar(select(func.count()).select_from(User)), 1)

        login = await self.client.post(
            "/api/v1/auth/login", json={"email": email, "password": password}
        )
        self.assertEqual(login.status_code, 200)
        profile = await self.client.get("/api/v1/me")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["role"], "buyer")
        rejected = await self.client.post(
            "/api/v1/auth/register", json={"email": email, "password": password, "role": "admin"}
        )
        self.assertEqual(rejected.status_code, 422)
        self.assertNotIn("set-cookie", rejected.headers)
        self.assertEqual((await self.client.get("/api/v1/me")).json(), profile.json())
        admin_probe = await self.client.get("/api/v1/admin/access-check")
        self.assertEqual(admin_probe.status_code, 403)
        assert_error_envelope(self, admin_probe, "FORBIDDEN")

    async def test_auth_writes_require_one_exact_origin_before_database_changes(self) -> None:
        credentials = {"email": "csrf-check@example.com", "password": "csrf-password"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver"
        ) as no_origin:
            invalid_headers: list[list[tuple[str, str]]] = [
                [],
                [("origin", "null")],
                [("origin", "https://attacker.example")],
                [("origin", "http://testserver/extra-path")],
                [("origin", "http://testserver:0")],
                [("origin", "http://testserver:")],
                [("origin", "http://testserver?")],
                [("origin", "http://testserver#")],
                [("origin", "http://test\tserver")],
                [("origin", "http://testserver"), ("origin", "https://attacker.example")],
            ]
            for headers in invalid_headers:
                with self.subTest(headers=headers):
                    rejected = await no_origin.post(
                        "/api/v1/auth/register", json=credentials, headers=headers
                    )
                    self.assertEqual(rejected.status_code, 403)
                    error = assert_error_envelope(self, rejected, "CSRF_VALIDATION_FAILED")
                    self.assertFalse(error["retryable"])
                    self.assertNotIn("set-cookie", rejected.headers)

            with self.factory() as session:
                self.assertEqual(session.scalar(select(func.count()).select_from(User)), 0)

            created = await self.client.post("/api/v1/auth/register", json=credentials)
            self.assertEqual(created.status_code, 201, created.text)
            for headers in invalid_headers:
                rejected = await no_origin.post(
                    "/api/v1/auth/login", json=credentials, headers=headers
                )
                self.assertEqual(rejected.status_code, 403)
                assert_error_envelope(self, rejected, "CSRF_VALIDATION_FAILED")
                self.assertNotIn("set-cookie", rejected.headers)

            with self.factory() as session:
                self.assertEqual(session.scalar(select(func.count()).select_from(UserSession)), 0)

            login = await self.client.post("/api/v1/auth/login", json=credentials)
            self.assertEqual(login.status_code, 200, login.text)
            session_id = login.cookies[SESSION_COOKIE_NAME]
            cookie = ("cookie", f"{SESSION_COOKIE_NAME}={session_id}")
            for headers in invalid_headers:
                rejected_headers = [cookie, *headers]
                rejected = await no_origin.post(
                    "/api/v1/auth/logout", headers=rejected_headers
                )
                self.assertEqual(rejected.status_code, 403)
                assert_error_envelope(self, rejected, "CSRF_VALIDATION_FAILED")
                self.assertNotIn("set-cookie", rejected.headers)

            self.assertEqual((await self.client.get("/api/v1/me")).status_code, 200)
            with self.factory() as session:
                stored = session.get(UserSession, UUID(session_id))
                self.assertIsNotNone(stored)
                assert stored is not None
                self.assertIsNone(stored.revoked_at)

            logout = await self.client.post("/api/v1/auth/logout")
            self.assertEqual((logout.status_code, logout.content), (204, b""))
            self.assertEqual((await self.client.get("/api/v1/me")).status_code, 401)

    async def test_origin_uses_one_valid_host_and_normalizes_default_ports(self) -> None:
        path = "/api/v1/auth/logout"
        for host in ("testserver?", "testserver#", "testserver/", "[bad"):
            with self.subTest(host=host):
                response = await self.client.post(path, headers={"host": host})
                self.assertEqual(response.status_code, 403)
                assert_error_envelope(self, response, "CSRF_VALIDATION_FAILED")
                self.assertNotIn("set-cookie", response.headers)
        duplicate = await self.client.post(path, headers=[("host", "testserver")] * 2)
        self.assertEqual(duplicate.status_code, 403)
        for base, origin in (
            ("http://testserver", "http://TESTSERVER:80"),
            ("https://testserver", "https://testserver:443"),
            ("https://[::1]:8080", "https://[::1]:8080"),
        ):
            with self.subTest(base=base):
                response = await self.client.post(base + path, headers={"origin": origin})
                self.assertEqual(response.status_code, 204)

    async def test_registration_does_not_label_unrelated_integrity_errors_as_email_conflicts(
        self,
    ) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_write BEFORE INSERT ON users "
                "BEGIN SELECT RAISE(ABORT, 'PRIVATE-CONSTRAINT'); END"
            )
        response = await self.client.post(
            "/api/v1/auth/register", json={"email": "test@example.com", "password": "test-only"}
        )
        self.assertEqual(response.status_code, 500)
        assert_error_envelope(self, response, "INTERNAL_ERROR")
        self.assertNotIn("PRIVATE-CONSTRAINT", response.text + self.log_stream.getvalue())
        with self.factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(User)), 0)

    async def test_missing_hash_never_authenticates_even_if_dummy_verification_succeeds(
        self,
    ) -> None:
        with self.factory() as session:
            session.add(User(email="empty@example.com", password_hash=""))
            session.commit()
        with patch.object(PasswordHasher, "verify", return_value=True) as verify:
            response = await self.client.post(
                "/api/v1/auth/login", json={"email": "empty@example.com", "password": "test-only"}
            )
        verify.assert_called_once()
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("set-cookie", response.headers)
        with self.factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(UserSession)), 0)

    async def test_unicode_email_round_trip_and_password_whitespace(self) -> None:
        credentials = {"email": "ĐỨC@example.com", "password": "  Mật khẩu thử  "}
        created = await self.client.post("/api/v1/auth/register", json=credentials)
        self.assertEqual(created.status_code, 201)
        wrong = await self.client.post(
            "/api/v1/auth/login", json={**credentials, "password": credentials["password"].strip()}
        )
        self.assertEqual(wrong.status_code, 401)
        correct = await self.client.post("/api/v1/auth/login", json=credentials)
        self.assertEqual(correct.status_code, 200)
        self.assertEqual((await self.client.get("/api/v1/me")).json()["id"], created.json()["id"])

    async def test_noncanonical_cookie_cannot_read_or_revoke_a_session(self) -> None:
        credentials = {"email": "cookie@example.com", "password": "test-only"}
        await self.client.post("/api/v1/auth/register", json=credentials)
        login = await self.client.post("/api/v1/auth/login", json=credentials)
        original = login.cookies[SESSION_COOKIE_NAME]
        headers = {"cookie": f"{SESSION_COOKIE_NAME}={original[:2]}-{original[2:]}"}
        invalid = await self.client.get("/api/v1/me", headers=headers)
        self.assertEqual(invalid.status_code, 401)
        self.assertEqual(
            (await self.client.post("/api/v1/auth/logout", headers=headers)).status_code, 204
        )
        valid = await self.client.get(
            "/api/v1/me", headers={"cookie": f"{SESSION_COOKIE_NAME}={original}"}
        )
        self.assertEqual(valid.status_code, 200)

    async def test_ambiguous_session_cookies_never_select_or_revoke_a_user(self) -> None:
        pairs = []
        for role in ("buyer", "admin"):
            user_id, session_id = uuid4(), uuid4()
            with self.factory() as db:
                db.add(User(id=user_id, email=f"{role}@example.com", role=role))
                db.add(
                    UserSession(
                        id=session_id,
                        user_id=user_id,
                        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                    )
                )
                db.commit()
            pairs.append(f"{SESSION_COOKIE_NAME}={session_id}")
        buyer, admin = pairs
        for cookies in (
            [f"{buyer}; {admin}"],
            [f"{admin}; {buyer}"],
            [f"{buyer}; {buyer}"],
            [buyer, admin],
            [admin, buyer],
            [buyer.replace("=", '="') + '"'],
            [f"{SESSION_COOKIE_NAME} =bad; {buyer}"],
        ):
            headers = [("cookie", value) for value in cookies]
            with patch("app.api.v1.auth.get_db") as database:
                for path in ("/api/v1/me", "/api/v1/admin/access-check"):
                    response = await self.client.get(path, headers=headers)
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.headers["cache-control"], "no-store")
                    assert_error_envelope(self, response, "UNAUTHENTICATED")
                logout = await self.client.post("/api/v1/auth/logout", headers=headers)
                self.assertEqual(logout.status_code, 204)
                database.assert_not_called()
        for pair, role in zip(pairs, ("buyer", "admin"), strict=True):
            profile = await self.client.get("/api/v1/me", headers={"cookie": f"other=ok; {pair}"})
            self.assertEqual(profile.json()["role"], role)

    async def test_login_failures_share_one_safe_401_message(self) -> None:
        await self.client.post(
            "/api/v1/auth/register",
            json={"email": "buyer@example.com", "password": "correct-password"},
        )
        with self.factory() as session:
            session.add(User(email="seeded@example.com", role="buyer"))
            session.add(User(email="buyer-a@intentshop.invalid", role="buyer"))
            session.add(User(email="corrupt@example.com", password_hash="lỗi"))
            session.commit()

        attempts = (
            {"email": "missing@example.com", "password": "wrong-password"},
            {"email": "buyer@example.com", "password": "wrong-password"},
            {"email": "seeded@example.com", "password": "wrong-password"},
            {"email": "buyer-a@intentshop.invalid", "password": "wrong-password"},
            {"email": "corrupt@example.com", "password": "wrong-password"},
        )
        errors = []
        for payload in attempts:
            response = await self.client.post("/api/v1/auth/login", json=payload)
            self.assertEqual(response.status_code, 401)
            self.assertNotIn("set-cookie", response.headers)
            self.assertNotIn(payload["password"], response.text + self.log_stream.getvalue())
            error = assert_error_envelope(self, response, "INVALID_CREDENTIALS")
            errors.append({name: error[name] for name in ("code", "message", "retryable")})

        self.assertTrue(all(error == errors[0] for error in errors))
        with self.factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(UserSession)), 0)

    async def test_failed_commit_does_not_issue_or_clear_cookie_and_can_be_retried(self) -> None:
        credentials = {"email": "retry@example.com", "password": "test-only"}

        def abort_commit(session: Session) -> None:
            session.flush()
            raise OperationalError("PRIVATE-WRITE", None, RuntimeError("offline"))

        for route, status in (("register", 201), ("login", 200), ("logout", 204)):
            path = f"/api/v1/auth/{route}"
            payload = None if route == "logout" else credentials
            event.listen(self.factory, "before_commit", abort_commit)
            try:
                failed = await self.client.post(path, json=payload)
            finally:
                event.remove(self.factory, "before_commit", abort_commit)
            self.assertEqual(failed.status_code, 503)
            assert_error_envelope(self, failed, "DEPENDENCY_UNAVAILABLE")
            self.assertNotIn("set-cookie", failed.headers)
            self.assertNotIn("PRIVATE-WRITE", failed.text + self.log_stream.getvalue())
            with self.factory() as db:
                self.assertEqual(
                    db.scalar(select(func.count()).select_from(User)), int(route != "register")
                )
                self.assertEqual(
                    db.scalar(select(func.count()).select_from(UserSession)), int(route == "logout")
                )
            if route == "logout":
                self.assertEqual((await self.client.get("/api/v1/me")).status_code, 200)
            self.assertEqual((await self.client.post(path, json=payload)).status_code, status)
        self.assertEqual((await self.client.get("/api/v1/me")).status_code, 401)

    async def test_login_creates_fresh_db_sessions_and_secure_cookie_attributes(self) -> None:
        password = "login-password-that-must-stay-private"
        registration = await self.client.post(
            "/api/v1/auth/register",
            json={"email": "Buyer@example.com", "password": password},
        )
        self.assertEqual(registration.status_code, 201)

        with patch.dict("os.environ", {SESSION_COOKIE_SECURE_ENV: "auto"}):
            first = await self.client.post(
                "/api/v1/auth/login",
                json={"email": "BUYER@example.com", "password": password},
            )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), {"authenticated": True})
        self.assertEqual(first.headers["cache-control"], "no-store")
        self.assertNotIn(password, first.text + self.log_stream.getvalue())
        first_cookie = first.headers["set-cookie"]
        self.assertIn("httponly", first_cookie.lower())
        self.assertIn("samesite=lax", first_cookie.lower())
        self.assertIn("max-age=43200", first_cookie.lower())
        self.assertNotIn("secure", first_cookie.lower())

        secure_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="https://testserver",
            headers={"origin": "https://testserver"},
        )
        try:
            with patch.dict("os.environ", {SESSION_COOKIE_SECURE_ENV: "auto"}):
                second = await secure_client.post(
                    "/api/v1/auth/login",
                    json={"email": "buyer@example.com", "password": password},
                )
        finally:
            await secure_client.aclose()
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json(), {"authenticated": True})
        second_cookie = second.headers["set-cookie"]
        self.assertIn("secure", second_cookie.lower())
        first_id = first.cookies[SESSION_COOKIE_NAME]
        second_id = second.cookies[SESSION_COOKIE_NAME]
        self.assertNotEqual(first_id, second_id)

        with self.factory() as session:
            rows = session.scalars(select(UserSession).order_by(UserSession.id)).all()
            self.assertEqual(len(rows), 2)
            self.assertEqual({str(row.id) for row in rows}, {first_id, second_id})
            self.assertEqual(len({row.user_id for row in rows}), 1)
            for row in rows:
                expiry = row.expires_at
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                self.assertGreater(expiry, datetime.now(timezone.utc))

    async def test_login_rate_limiter_blocks_then_recovers_and_scopes_by_client(self) -> None:
        now = [1_000.0]
        limiter = LoginAttemptLimiter(clock=lambda: now[0])
        credentials = {"email": "be013-buyer@example.com", "password": "BE013-CORRECT-PASSWORD"}
        created = await self.client.post("/api/v1/auth/register", json=credentials)
        self.assertEqual(created.status_code, 201)

        with patch("app.api.v1.auth.login_attempt_limiter", limiter):
            for _ in range(5):
                failed = await self.client.post(
                    "/api/v1/auth/login",
                    json={"email": credentials["email"], "password": "BE013-WRONG-PASSWORD"},
                )
                self.assertEqual(failed.status_code, 401)
                self.assertEqual(failed.json()["error"]["code"], "INVALID_CREDENTIALS")
                self.assertNotIn("set-cookie", failed.headers)

            with patch("app.api.v1.auth.password_hasher") as hasher:
                blocked = await self.client.post(
                    "/api/v1/auth/login",
                    json={**credentials, "email": credentials["email"].upper()},
                )
                hasher.verify.assert_not_called()
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(int(blocked.headers["retry-after"]), 900)
            self.assertTrue(assert_error_envelope(self, blocked, "RATE_LIMITED")["retryable"])
            self.assertNotIn("set-cookie", blocked.headers)
            with self.factory() as session:
                self.assertEqual(
                    session.scalar(select(func.count()).select_from(UserSession)), 0
                )

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app, client=("203.0.113.25", 4400)),
                base_url="http://testserver",
                headers={"origin": "http://testserver"},
            ) as other_client:
                other_login = await other_client.post("/api/v1/auth/login", json=credentials)
                self.assertEqual(other_login.status_code, 200, other_login.text)
                self.assertEqual((await other_client.get("/api/v1/me")).status_code, 200)

            now[0] += 899.5
            still_blocked = await self.client.post("/api/v1/auth/login", json=credentials)
            self.assertEqual(still_blocked.status_code, 429)
            self.assertEqual(still_blocked.headers["retry-after"], "1")
            now[0] += 0.5
            recovered = await self.client.post("/api/v1/auth/login", json=credentials)
            self.assertEqual(recovered.status_code, 200, recovered.text)
            self.assertEqual((await self.client.get("/api/v1/me")).status_code, 200)

            reset_probe = await self.client.post(
                "/api/v1/auth/login",
                json={"email": credentials["email"], "password": "BE013-WRONG-PASSWORD"},
            )
            self.assertEqual(reset_probe.status_code, 401)
            after_success = await self.client.post("/api/v1/auth/login", json=credentials)
            self.assertEqual(after_success.status_code, 200)

    async def test_login_only_charges_failed_verifications_and_resets_after_commit(self) -> None:
        path = "/api/v1/auth/login"
        credentials = {"email": "reset-check@example.com", "password": "local-test"}
        wrong = {**credentials, "password": "incorrect"}
        registered = await self.client.post("/api/v1/auth/register", json=credentials)
        self.assertEqual(registered.status_code, 201)

        def fail_commit(_session: Session) -> None:
            raise OperationalError("commit", None, RuntimeError("offline"))

        with patch("app.api.v1.auth.login_attempt_limiter", LoginAttemptLimiter(limit=2)):
            self.assertEqual((await self.client.post(path, json=wrong)).status_code, 401)
            event.listen(self.factory, "before_commit", fail_commit)
            try:
                failed = await self.client.post(path, json=credentials)
            finally:
                event.remove(self.factory, "before_commit", fail_commit)
            self.assertEqual(failed.status_code, 503)
            self.assertNotIn("set-cookie", failed.headers)
            self.assertEqual((await self.client.post(path, json=credentials)).status_code, 200)
            for _ in range(2):
                self.assertEqual((await self.client.post(path, json=wrong)).status_code, 401)
            self.assertEqual((await self.client.post(path, json=credentials)).status_code, 429)
            self.assertEqual((await self.client.get("/api/v1/me")).status_code, 200)

    async def test_cookie_secure_always_policy_preserves_guest_buyer_and_admin_matrix(self) -> None:
        password = "BE011-ROLE-MATRIX-PASSWORD"
        credentials = [
            ("buyer-a@example.com", password, "buyer"),
            ("buyer-b@example.com", password, "buyer"),
            ("admin@example.com", password, "admin"),
        ]
        for email, secret, _role in credentials[:2]:
            created = await self.client.post(
                "/api/v1/auth/register", json={"email": email, "password": secret}
            )
            self.assertEqual(created.status_code, 201, created.text)
        with self.factory() as session:
            session.add(
                User(
                    id=uuid4(),
                    email=credentials[2][0],
                    password_hash=PasswordHasher().hash(credentials[2][1]),
                    role="admin",
                )
            )
            session.commit()

        self.client.cookies.clear()
        guest = await self.client.get("/api/v1/me")
        self.assertEqual(guest.status_code, 401)
        assert_error_envelope(self, guest, "UNAUTHENTICATED")

        with patch.dict("os.environ", {SESSION_COOKIE_SECURE_ENV: "always"}):
            for email, secret, role in credentials:
                with self.subTest(email=email):
                    self.client.cookies.clear()
                    login = await self.client.post(
                        "/api/v1/auth/login", json={"email": email, "password": secret}
                    )
                    self.assertEqual(login.status_code, 200, login.text)
                    cookie = login.headers["set-cookie"].lower()
                    for attribute in ("secure", "httponly", "samesite=lax", "path=/"):
                        self.assertIn(attribute, cookie)
                    session_id = login.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
                    headers = {"cookie": f"{SESSION_COOKIE_NAME}={session_id}"}

                    profile = await self.client.get("/api/v1/me", headers=headers)
                    self.assertEqual(profile.status_code, 200, profile.text)
                    self.assertEqual(profile.json()["email"], email)
                    self.assertEqual(profile.json()["role"], role)
                    self.assertNotIn("password_hash", profile.text)

                    logout = await self.client.post("/api/v1/auth/logout", headers=headers)
                    self.assertEqual(logout.status_code, 204)
                    self.assertEqual(logout.content, b"")
                    cleared = logout.headers["set-cookie"].lower()
                    for attribute in ("secure", "httponly", "samesite=lax", "path=/", "max-age=0"):
                        self.assertIn(attribute, cleared)
                    denied = await self.client.get("/api/v1/me", headers=headers)
                    self.assertEqual(denied.status_code, 401)

    async def test_invalid_cookie_secure_policy_fails_before_database_changes(self) -> None:
        email = "be011-invalid-policy@example.com"
        password = "BE011-INVALID-POLICY-PASSWORD"
        created = await self.client.post(
            "/api/v1/auth/register", json={"email": email, "password": password}
        )
        self.assertEqual(created.status_code, 201)

        with patch.dict("os.environ", {SESSION_COOKIE_SECURE_ENV: "sometimes"}):
            login = await self.client.post(
                "/api/v1/auth/login", json={"email": email, "password": password}
            )
        self.assertEqual(login.status_code, 500)
        assert_error_envelope(self, login, "INTERNAL_ERROR")
        self.assertNotIn("set-cookie", login.headers)
        self.assertNotIn("sometimes", login.text + self.log_stream.getvalue())
        with self.factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(UserSession)), 0)

        with patch.dict("os.environ", {SESSION_COOKIE_SECURE_ENV: "auto"}):
            valid_login = await self.client.post(
                "/api/v1/auth/login", json={"email": email, "password": password}
            )
        self.assertEqual(valid_login.status_code, 200)
        session_id = valid_login.cookies[SESSION_COOKIE_NAME]
        headers = {"cookie": f"{SESSION_COOKIE_NAME}={session_id}"}
        with patch.dict("os.environ", {SESSION_COOKIE_SECURE_ENV: "sometimes"}):
            failed_logout = await self.client.post("/api/v1/auth/logout", headers=headers)
        self.assertEqual(failed_logout.status_code, 500)
        assert_error_envelope(self, failed_logout, "INTERNAL_ERROR")
        self.assertNotIn("set-cookie", failed_logout.headers)
        self.assertEqual((await self.client.get("/api/v1/me", headers=headers)).status_code, 200)
        with self.factory() as session:
            stored = session.get(UserSession, UUID(session_id))
            self.assertIsNotNone(stored)
            assert stored is not None
            self.assertIsNone(stored.revoked_at)

        with patch.dict("os.environ", {SESSION_COOKIE_SECURE_ENV: "auto"}):
            restored_logout = await self.client.post("/api/v1/auth/logout", headers=headers)
        self.assertEqual(restored_logout.status_code, 204)
        self.assertEqual((await self.client.get("/api/v1/me", headers=headers)).status_code, 401)

    async def test_me_returns_only_public_profile_for_active_session(self) -> None:
        registration = await self.client.post(
            "/api/v1/auth/register",
            json={"email": "profile@example.com", "password": "profile-password"},
        )
        self.assertEqual(registration.status_code, 201)
        login = await self.client.post(
            "/api/v1/auth/login",
            json={"email": "profile@example.com", "password": "profile-password"},
        )
        self.assertEqual(login.status_code, 200)

        profile = await self.client.get("/api/v1/me")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(
            profile.json(),
            {
                "id": registration.json()["id"],
                "email": "profile@example.com",
                "role": "buyer",
            },
        )
        self.assertEqual(profile.headers["cache-control"], "no-store")
        self.assertNotIn("password_hash", profile.text)
        self.assertNotIn("email_normalized", profile.text)

        self.client.cookies.clear()
        missing = await self.client.get("/api/v1/me")
        self.assertEqual(missing.status_code, 401)
        assert_error_envelope(self, missing, "UNAUTHENTICATED")
        self.client.cookies.set(SESSION_COOKIE_NAME, "not-a-session-uuid")
        malformed = await self.client.get("/api/v1/me")
        self.assertEqual(malformed.status_code, 401)
        assert_error_envelope(self, malformed, "UNAUTHENTICATED")

        user_id = UUID(registration.json()["id"])
        expired_id = uuid4()
        revoked_id = uuid4()
        now = datetime.now(timezone.utc)
        with self.factory() as session:
            session.add_all(
                [
                    UserSession(
                        id=expired_id,
                        user_id=user_id,
                        expires_at=now - timedelta(seconds=1),
                    ),
                    UserSession(
                        id=revoked_id,
                        user_id=user_id,
                        expires_at=now + timedelta(hours=1),
                        revoked_at=now,
                    ),
                ]
            )
            session.commit()

        for inactive_id in (expired_id, revoked_id):
            with self.subTest(session_id=str(inactive_id)):
                self.client.cookies.set(SESSION_COOKIE_NAME, str(inactive_id))
                inactive = await self.client.get("/api/v1/me")
                self.assertEqual(inactive.status_code, 401)
                assert_error_envelope(self, inactive, "UNAUTHENTICATED")

        admin_id = uuid4()
        admin_session_id = uuid4()
        with self.factory() as session:
            session.add(User(id=admin_id, email="admin-profile@example.com", role="admin"))
            session.add(
                UserSession(
                    id=admin_session_id,
                    user_id=admin_id,
                    expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                )
            )
            session.commit()
        self.client.cookies.set(SESSION_COOKIE_NAME, str(admin_session_id))
        admin_profile = await self.client.get("/api/v1/me")
        self.assertEqual(admin_profile.status_code, 200)
        self.assertEqual(
            admin_profile.json(),
            {
                "id": str(admin_id),
                "email": "admin-profile@example.com",
                "role": "admin",
            },
        )

    async def test_admin_access_check_uses_active_database_role(self) -> None:
        path = "/api/v1/admin/access-check"
        guest = await self.client.get(path)
        self.assertEqual(guest.status_code, 401)
        assert_error_envelope(self, guest, "UNAUTHENTICATED")

        self.client.cookies.set(SESSION_COOKIE_NAME, "not-a-session-uuid")
        malformed = await self.client.get(path)
        self.assertEqual(malformed.status_code, 401)
        assert_error_envelope(self, malformed, "UNAUTHENTICATED")

        now = datetime.now(timezone.utc)
        accounts = [
            (uuid4(), "be014-buyer-a@example.com", "buyer", uuid4()),
            (uuid4(), "be014-buyer-b@example.com", "buyer", uuid4()),
            (uuid4(), "be014-admin@example.com", "admin", uuid4()),
        ]
        expired_id = uuid4()
        revoked_id = uuid4()
        with self.factory() as session:
            session.add_all(
                [
                    User(id=user_id, email=email, role=role)
                    for user_id, email, role, _session_id in accounts
                ]
            )
            session.add_all(
                [
                    UserSession(
                        id=session_id,
                        user_id=user_id,
                        expires_at=now + timedelta(hours=1),
                    )
                    for user_id, _email, _role, session_id in accounts
                ]
                + [
                    UserSession(
                        id=expired_id,
                        user_id=accounts[2][0],
                        expires_at=now - timedelta(seconds=1),
                    ),
                    UserSession(
                        id=revoked_id,
                        user_id=accounts[2][0],
                        expires_at=now + timedelta(hours=1),
                        revoked_at=now,
                    ),
                ]
            )
            session.commit()

        for session_id in (expired_id, revoked_id):
            self.client.cookies.set(SESSION_COOKIE_NAME, str(session_id))
            inactive = await self.client.get(path)
            self.assertEqual(inactive.status_code, 401)
            assert_error_envelope(self, inactive, "UNAUTHENTICATED")

        for user_id, email, role, session_id in accounts:
            with self.subTest(role=role, email=email):
                headers = {
                    "cookie": f"{SESSION_COOKIE_NAME}={session_id}",
                    "x-user-role": "admin",
                }
                profile = await self.client.get("/api/v1/me", headers=headers)
                self.assertEqual(profile.status_code, 200)
                self.assertEqual(profile.json(), {"id": str(user_id), "email": email, "role": role})

                access = await self.client.get(path, headers=headers)
                if role == "admin":
                    self.assertEqual(access.status_code, 200, access.text)
                    self.assertEqual(access.json(), {"authorized": True, "role": "admin"})
                    self.assertEqual(access.headers["cache-control"], "no-store")
                else:
                    self.assertEqual(access.status_code, 403)
                    self.assertEqual(access.headers["cache-control"], "no-store")
                    error = assert_error_envelope(self, access, "FORBIDDEN")
                    self.assertFalse(error["retryable"])
                    self.assertEqual(error["message"], "The request is not permitted.")

        self.assertNotIn("be014-", self.log_stream.getvalue())

    async def test_logout_revokes_session_clears_cookie_and_is_idempotent(self) -> None:
        registration = await self.client.post(
            "/api/v1/auth/register",
            json={"email": "logout@example.com", "password": "logout-password"},
        )
        self.assertEqual(registration.status_code, 201)
        login = await self.client.post(
            "/api/v1/auth/login",
            json={"email": "logout@example.com", "password": "logout-password"},
        )
        self.assertEqual(login.status_code, 200)
        session_id = login.cookies[SESSION_COOKIE_NAME]
        profile_before_logout = await self.client.get("/api/v1/me")
        self.assertEqual(profile_before_logout.status_code, 200)

        logout = await self.client.post("/api/v1/auth/logout")
        self.assertEqual(logout.status_code, 204)
        self.assertEqual(logout.content, b"")
        self.assertNotIn(SESSION_COOKIE_NAME, self.client.cookies)
        self.assertEqual(logout.headers["cache-control"], "no-store")
        self.assertTrue(logout.headers.get("x-request-id"))
        cleared_cookie = logout.headers["set-cookie"].lower()
        self.assertIn("max-age=0", cleared_cookie)
        self.assertIn("httponly", cleared_cookie)
        self.assertIn("samesite=lax", cleared_cookie)
        self.assertNotIn("secure", cleared_cookie)
        self.assertNotIn(session_id, logout.text + self.log_stream.getvalue())

        profile_after_logout = await self.client.get("/api/v1/me")
        self.assertEqual(profile_after_logout.status_code, 401)
        assert_error_envelope(self, profile_after_logout, "UNAUTHENTICATED")
        with self.factory() as session:
            stored = session.get(UserSession, UUID(session_id))
            self.assertIsNotNone(stored)
            assert stored is not None
            self.assertIsNotNone(stored.revoked_at)
            revoked_at = stored.revoked_at

        self.client.cookies.set(SESSION_COOKIE_NAME, session_id)
        repeated = await self.client.post("/api/v1/auth/logout")
        self.assertEqual(repeated.status_code, 204)
        self.assertEqual(repeated.content, b"")
        self.assertIn("max-age=0", repeated.headers["set-cookie"].lower())
        with self.factory() as session:
            stored = session.get(UserSession, UUID(session_id))
            self.assertIsNotNone(stored)
            assert stored is not None
            self.assertEqual(stored.revoked_at, revoked_at)

        self.client.cookies.set(SESSION_COOKIE_NAME, session_id)
        stale_profile = await self.client.get("/api/v1/me")
        self.assertEqual(stale_profile.status_code, 401)
        assert_error_envelope(self, stale_profile, "UNAUTHENTICATED")

        self.client.cookies.clear()
        missing = await self.client.post("/api/v1/auth/logout")
        self.client.cookies.set(SESSION_COOKIE_NAME, "not-a-session-uuid")
        malformed = await self.client.post("/api/v1/auth/logout")
        self.assertNotIn("not-a-session-uuid", self.log_stream.getvalue())
        self.client.cookies.set(SESSION_COOKIE_NAME, str(uuid4()))
        unknown = await self.client.post("/api/v1/auth/logout")
        for response in (missing, malformed, unknown):
            self.assertEqual(response.status_code, 204)
            self.assertEqual(response.content, b"")
            self.assertIn("Max-Age=0", response.headers["set-cookie"])

        secure_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="https://testserver",
            headers={"origin": "https://testserver"},
        )
        try:
            secure_login = await secure_client.post(
                "/api/v1/auth/login",
                json={"email": "logout@example.com", "password": "logout-password"},
            )
            secure_logout = await secure_client.post("/api/v1/auth/logout")
            secure_profile = await secure_client.get("/api/v1/me")
        finally:
            await secure_client.aclose()
        self.assertEqual(secure_login.status_code, 200)
        self.assertEqual(secure_logout.status_code, 204)
        self.assertEqual(secure_logout.content, b"")
        self.assertIn("secure", secure_logout.headers["set-cookie"].lower())
        self.assertEqual(secure_profile.status_code, 401)


if __name__ == "__main__":
    unittest.main()
