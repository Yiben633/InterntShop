"""Offline contract tests for BE-001 and BE-003 health behavior."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))

from app.main import app


class ApiV1Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()

    async def test_liveness_returns_ok_without_database_configuration(self) -> None:
        with patch("app.database.load_database_settings", return_value={}):
            response = await self.client.get("/api/v1/health/live")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertTrue(response.headers["content-type"].startswith("application/json"))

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
        self.assertEqual(
            response.json(),
            {
                "detail": {
                    "code": "DATABASE_UNAVAILABLE",
                    "message": "Database is not ready.",
                }
            },
        )
        self.assertNotIn("Traceback", response.text)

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
                self.assertEqual(
                    response.json(),
                    {
                        "error": {
                            "code": "UNSUPPORTED_API_VERSION",
                            "message": "The requested API version is not supported.",
                            "supported_versions": ["v1"],
                        }
                    },
                )
                self.assertNotIn("Traceback", response.text)

    async def test_unknown_route_inside_supported_version_remains_not_found(self) -> None:
        response = await self.client.get("/api/v1/not-a-route")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Not Found"})

    async def test_wrong_method_is_rejected_without_changing_health(self) -> None:
        response = await self.client.post("/api/v1/health/live", json={"status": "down"})

        self.assertEqual(response.status_code, 405)
        live_response = await self.client.get("/api/v1/health/live")
        self.assertEqual(live_response.json(), {"status": "ok"})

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

    async def test_api_docs_are_available(self) -> None:
        response = await self.client.get("/docs")

        self.assertEqual(response.status_code, 200)
        self.assertIn("IntentShop API", response.text)


if __name__ == "__main__":
    unittest.main()
