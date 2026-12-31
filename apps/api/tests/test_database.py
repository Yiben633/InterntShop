"""Database URL and request-session tests for BE-002."""

import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))

from app.database import (
    DatabaseConfigurationError,
    dispose_database_engines,
    get_db,
    get_session_factory,
    load_database_settings,
    resolve_database_url,
    resolve_migration_url,
)
from app.main import create_app


def valid_settings() -> dict[str, str]:
    return {
        "POSTGRES_PORT": "55432",
        "POSTGRES_USER": "intentshop",
        "POSTGRES_APP_USER": "intentshop_app",
        "POSTGRES_MIGRATION_USER": "intentshop_migrator",
        "POSTGRES_DB_DEV": "intentshop_dev",
        "POSTGRES_DB_TEST": "intentshop_test",
        "DATABASE_URL_DEV": ("postgresql://intentshop_app:dev-pass@127.0.0.1:55432/intentshop_dev"),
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
        values = (
            session.execute(text("SELECT value FROM be002_probe ORDER BY value")).scalars().all()
        )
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

    def test_interpolated_urls_use_the_process_port_for_both_targets(self) -> None:
        example = API_ROOT.parents[1] / "infra/.env.example"
        settings = load_database_settings(example, {"POSTGRES_PORT": "56012"})
        for target in ("dev", "test"):
            url = resolve_database_url({**settings, "INTENTSHOP_DB_TARGET": target})
            self.assertEqual(url.port, 56012)
            self.assertEqual(url.database, f"intentshop_{target}")
            migration = resolve_migration_url(settings, target)
            self.assertEqual((migration.host, migration.port, migration.database),
                             (url.host, url.port, url.database))
            self.assertEqual(migration.username, "intentshop_migrator")

    def test_migration_requires_explicit_target_and_rejects_connection_overrides(self) -> None:
        settings = load_database_settings(API_ROOT.parents[1] / "infra/.env.example", {})
        with self.assertRaises(DatabaseConfigurationError):
            resolve_migration_url(settings, "")
        url = settings["DATABASE_MIGRATION_URL_TEST"]
        for bad in (
            url + "?password=private-probe", url + "?PassFile=file", url + "?connect_timeout=0",
            url.replace("127.0.0.1", ""), url.replace("55432", "0"), url.replace("55432", "65536"),
            url.replace("intentshop_migrator", "intentshop_app"),
            url.replace("intentshop_test", "intentshop_dev"),
            url.replace(":" + settings["POSTGRES_MIGRATION_PASSWORD"], ""),
        ):
            with self.subTest(case=bad.split("@")[-1].split("?")[0]):
                with self.assertRaises(DatabaseConfigurationError) as error:
                    resolve_migration_url({**settings, "DATABASE_MIGRATION_URL_TEST": bad}, "test")
                self.assertNotIn("private-probe", str(error.exception))

    def test_both_roles_reject_inconsistent_role_sets(self) -> None:
        settings = load_database_settings(API_ROOT.parents[1] / "infra/.env.example", {})
        for role in ("intentshop", "pg_reader", "public", "postgres", "intentshop_app"):
            bad = {**settings, "POSTGRES_MIGRATION_USER": role}
            with self.subTest(role=role):
                with self.assertRaises(DatabaseConfigurationError):
                    resolve_database_url(bad)
                with self.assertRaises(DatabaseConfigurationError):
                    resolve_migration_url(bad, "test")

    def test_disabled_or_unreadable_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_bytes(b"\xffnot-utf8")
            with self.assertRaises(DatabaseConfigurationError):
                load_database_settings(env_file, {})
            process = {"PYTHON_DOTENV_DISABLED": "1"}
            self.assertEqual(load_database_settings(env_file, process), process)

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
        for key in ("host", "user", "password", "dbname", "options", "port", "connect_timeout"):
            settings = valid_settings()
            settings["DATABASE_URL_DEV"] += f"?{key}=elsewhere"
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(DatabaseConfigurationError, "connection override"),
            ):
                resolve_database_url(settings)

    def test_target_cannot_alias_the_other_database_or_a_system_database(self) -> None:
        for target, other in (("dev", "test"), ("test", "dev")):
            for database in (f"intentshop_{other}", "postgres", "template0", "template1"):
                settings = valid_settings()
                settings["INTENTSHOP_DB_TARGET"] = target
                settings["POSTGRES_DB_" + target.upper()] = database
                key = "DATABASE_URL_" + target.upper()
                settings[key] = settings[key].rsplit("/", 1)[0] + "/" + database
                with (
                    self.subTest(target=target, database=database),
                    self.assertRaises(DatabaseConfigurationError),
                ):
                    resolve_database_url(settings)

    def test_invalid_host_port_or_privileged_app_role(self) -> None:
        for server in ("", "localhost:0", "LOCALHOST:5432", "127.0.0.1:65536"):
            settings = valid_settings()
            settings["DATABASE_URL_DEV"] = settings["DATABASE_URL_DEV"].replace(
                "127.0.0.1:55432", server
            )
            with self.subTest(server=server), self.assertRaises(DatabaseConfigurationError):
                resolve_database_url(settings)
        for role in ("intentshop", "intentshop_migrator", "postgres", "Bad Role"):
            settings = valid_settings()
            settings["POSTGRES_APP_USER"] = role
            settings["DATABASE_URL_DEV"] = settings["DATABASE_URL_DEV"].replace(
                "intentshop_app", role
            )
            with self.subTest(role=role), self.assertRaises(DatabaseConfigurationError):
                resolve_database_url(settings)


class EngineLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_creation_rotation_and_shutdown_dispose_pools(self) -> None:
        settings = valid_settings()
        engines = [Mock(spec=Engine) for _ in range(3)]
        app = create_app()
        dispose_database_engines()
        self.addCleanup(dispose_database_engines)
        with (
            patch("app.database.load_database_settings", return_value=settings),
            patch("app.database.create_engine", side_effect=engines) as build,
        ):
            async with app.router.lifespan_context(app):
                build.assert_not_called()
                with ThreadPoolExecutor(4) as pool:
                    factories = [pool.submit(get_session_factory) for _ in range(8)]
                self.assertEqual(len({f.result() for f in factories}), 1)
                build.assert_called_once()
                settings["INTENTSHOP_DB_TARGET"] = "test"
                get_session_factory()
                settings["DATABASE_URL_TEST"] = settings["DATABASE_URL_TEST"].replace(
                    "test-pass", "rotated"
                )
                get_session_factory()
                engines[0].dispose.assert_called_once()
                engines[1].dispose.assert_not_called()
                engines[2].dispose.assert_not_called()
            for engine in engines:
                engine.dispose.assert_called_once()


class RequestSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        with self.engine.begin() as connection:
            connection.execute(text("CREATE TABLE be002_probe (value TEXT PRIMARY KEY)"))

        class TrackingSession(Session):
            closed = False

            def __init__(self, *args, **kwargs) -> None:
                super().__init__(*args, **kwargs)
                observed_sessions.append(self)

            def close(self) -> None:
                super().close()
                self.closed = True

        observed_sessions: list[TrackingSession] = []
        self.sessions = observed_sessions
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
        self.assertTrue(all(session.closed for session in self.sessions))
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
