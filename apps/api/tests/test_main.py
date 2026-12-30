"""Offline contract tests for the BE-001 API scaffold."""

import sys
import unittest
from pathlib import Path

import httpx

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

    async def test_live_and_ready_return_small_success_payloads(self) -> None:
        for path in ("/api/v1/health/live", "/api/v1/health/ready"):
            with self.subTest(path=path):
                response = await self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"status": "ok"})
                self.assertTrue(response.headers["content-type"].startswith("application/json"))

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

    async def test_api_docs_are_available(self) -> None:
        response = await self.client.get("/docs")

        self.assertEqual(response.status_code, 200)
        self.assertIn("IntentShop API", response.text)


if __name__ == "__main__":
    unittest.main()
