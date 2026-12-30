"""Database URL and request-session tests for BE-002."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))

from app.database import (
    DatabaseConfigurationError,
    get_db,
    load_database_settings,
    resolve_database_url,
)


def valid_settings() -> dict[str, str]:
    return {
        "POSTGRES_PORT": "55432",
        "POSTGRES_USER": "intentshop",
        "POSTGRES_APP_USER": "intentshop_app",
        "POSTGRES_MIGRATION_USER": "intentshop_migrator",
        "POSTGRES_DB_DEV": "intentshop_dev",
        "POSTGRES_DB_TEST": "intentshop_test",
        "DATABASE_URL_DEV": (
            "postgresql://intentshop_app:dev-pass@127.0.0.1:55432/intentshop_dev"
        ),
        "DATABASE_URL_TEST": (
            "postgresql://intentshop_app:test-pass@127.0.0.1:55432/intentshop_test"
        ),
    }


def create_probe_app() -> FastAPI:
    app = FastAPI()

    @app.post("/probe/commit/{value}")
    def commit_probe(value: str, session: Session = Depends(get_db)) -> dict[str, str]:  # noqa: B008
        with session.begin():
            session.execute(
                text("INSERT INTO be002_probe (value) VALUES (:value)"),
                {"value": value},
            )
        return {"stored": value}

    @app.post("/probe/fail/{value}")
    def fail_probe(value: str, session: Session = Depends(get_db)) -> None:  # noqa: B008
        session.execute(
            text("INSERT INTO be002_probe (value) VALUES (:value)"),
            {"value": value},
        )
        raise HTTPException(status_code=409, detail="Intentional transaction failure")

    @app.get("/probe/values")
    def probe_values(session: Session = Depends(get_db)) -> dict[str, list[str]]:  # noqa: B008
        values = session.execute(
            text("SELECT value FROM be002_probe ORDER BY value")
        ).scalars().all()
        return {"values": list(values)}

    return app


class DatabaseConfigurationTests(unittest.TestCase):
    def test_default_target_selects_dev_and_normalizes_driver(self) -> None:
        url = resolve_database_url(valid_settings())

        self.assertIsInstance(url, URL)
        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertEqual(url.database, "intentshop_dev")
        self.assertEqual(url.username, "intentshop_app")
        self.assertEqual(url.port, 55432)

    def test_test_target_selects_only_test_database(self) -> None:
        settings = valid_settings()
        settings["INTENTSHOP_DB_TARGET"] = "test"

        url = resolve_database_url(settings)

        self.assertEqual(url.database, "intentshop_test")
        self.assertEqual(url.password, "test-pass")

    def test_process_environment_overrides_local_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("POSTGRES_PORT=55432\nMODE=local\n", encoding="utf-8")

            settings = load_database_settings(env_file, {"POSTGRES_PORT": "55433"})

        self.assertEqual(settings["POSTGRES_PORT"], "55433")
        self.assertEqual(settings["MODE"], "local")

    def test_missing_or_invalid_target_is_rejected(self) -> None:
        settings = valid_settings()
        settings.pop("DATABASE_URL_DEV")
        with self.assertRaisesRegex(DatabaseConfigurationError, "DATABASE_URL_DEV is missing"):
            resolve_database_url(settings)

        settings = valid_settings()
        settings["INTENTSHOP_DB_TARGET"] = "production"
        with self.assertRaisesRegex(DatabaseConfigurationError, "must be dev or test"):
            resolve_database_url(settings)

    def test_wrong_port_database_or_role_is_rejected_without_echoing_url(self) -> None:
        settings = valid_settings()
        settings["DATABASE_URL_DEV"] = (
            "postgresql://intentshop_app:private-probe@127.0.0.1:55433/intentshop_dev"
        )
        with self.assertRaises(DatabaseConfigurationError) as caught:
            resolve_database_url(settings)
        self.assertIn("port differs", str(caught.exception))
        self.assertNotIn("private-probe", str(caught.exception))

        settings = valid_settings()
        settings["DATABASE_URL_DEV"] = (
            "postgresql://intentshop_migrator:secret@127.0.0.1:55432/intentshop_dev"
        )
        with self.assertRaises(DatabaseConfigurationError) as caught:
            resolve_database_url(settings)
        self.assertIn("application role", str(caught.exception))
        self.assertNotIn("secret", str(caught.exception))

        settings = valid_settings()
        settings["DATABASE_URL_DEV"] = (
            "postgresql://intentshop_app:secret@127.0.0.1:55432/intentshop_test"
        )
        with self.assertRaisesRegex(DatabaseConfigurationError, "selected database"):
            resolve_database_url(settings)

    def test_connection_query_cannot_override_target(self) -> None:
        settings = valid_settings()
        settings["DATABASE_URL_DEV"] += "?host=elsewhere"

        with self.assertRaisesRegex(DatabaseConfigurationError, "connection override"):
            resolve_database_url(settings)


class RequestSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        with self.engine.begin() as connection:
            connection.execute(
                text("CREATE TABLE be002_probe (value TEXT PRIMARY KEY)")
            )

        self.sessions: list[Session] = []
        observed_sessions = self.sessions

        class TrackingSession(Session):
            def __init__(self, *args, **kwargs) -> None:
                super().__init__(*args, **kwargs)
                observed_sessions.append(self)

        self.session_factory = sessionmaker(
            bind=self.engine,
            class_=TrackingSession,
            autoflush=False,
            expire_on_commit=False,
        )
        self.factory_patch = patch(
            "app.database.get_session_factory",
            return_value=self.session_factory,
        )
        self.factory_patch.start()
        self.addCleanup(self.factory_patch.stop)
        self.app = create_probe_app()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.engine.dispose()

    def assert_distinct_closed_sessions(self, expected_count: int) -> None:
        self.assertEqual(len(self.sessions), expected_count)
        self.assertEqual(len({id(session) for session in self.sessions}), expected_count)
        self.assertTrue(all(not session.in_transaction() for session in self.sessions))

    async def test_failed_request_rolls_back_before_the_next_request(self) -> None:
        failed = await self.client.post("/probe/fail/should-not-persist")
        next_request = await self.client.get("/probe/values")

        self.assertEqual(failed.status_code, 409)
        self.assertEqual(next_request.status_code, 200)
        self.assertEqual(next_request.json(), {"values": []})
        self.assert_distinct_closed_sessions(2)

    async def test_successful_unit_of_work_is_visible_to_a_new_session(self) -> None:
        written = await self.client.post("/probe/commit/persisted")
        next_request = await self.client.get("/probe/values")

        self.assertEqual(written.status_code, 200)
        self.assertEqual(written.json(), {"stored": "persisted"})
        self.assertEqual(next_request.status_code, 200)
        self.assertEqual(next_request.json(), {"values": ["persisted"]})
        self.assert_distinct_closed_sessions(2)


if __name__ == "__main__":
    unittest.main()
