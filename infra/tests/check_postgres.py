"""Run database regressions on a fresh Compose project without user .env or volumes."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from threading import Barrier
from typing import Annotated
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
import psycopg
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from argon2 import PasswordHasher
from dotenv import dotenv_values
from fastapi import Depends
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))
sys.path.insert(0, str(ROOT / "infra/scripts"))
from app.api.v1.auth import SESSION_COOKIE_NAME, SESSION_COOKIE_SECURE_ENV
from app.database import dispose_database_engines, get_db, get_session_factory
from app.login_rate_limit import LoginAttemptLimiter
from app.main import app, create_app
from app.models import (
    Category,
    Inventory,
    LaptopSpec,
    Product,
    StockMovement,
    User,
    UserSession,
)
from app.stock_movements import StockMovementKeyReuseError, record_stock_movement
from app.structured_logging import create_access_logger
from seed_catalog import (
    CATALOG_PATH,
    OPENING_MOVEMENT_REASON,
    OPENING_MOVEMENT_TYPE,
    SOURCE_PROVENANCE,
    read_catalog,
    seed_catalog,
    seed_connectivity,
    seed_inventory,
    seed_laptop_specs,
    verify_catalog_snapshot,
)

EXAMPLE = ROOT / "infra/.env.example"
SCRIPTS = "/opt/intentshop-scripts/"
ALEMBIC_INI = str(ROOT / "IntentShop-Gemini/alembic.ini")
(HEAD,) = ScriptDirectory.from_config(Config(ALEMBIC_INI)).get_heads()


def revision_is_applied(revision_id: str) -> bool:
    revisions = ScriptDirectory.from_config(Config(ALEMBIC_INI))
    pending = [HEAD]
    visited = set()
    while pending:
        current_id = pending.pop()
        if current_id in visited:
            continue
        visited.add(current_id)
        current = revisions.get_revision(current_id)
        if current.revision == revision_id:
            return True
        parents = current.down_revision
        if isinstance(parents, str):
            pending.append(parents)
        elif parents:
            pending.extend(parents)
    return False


def free_host_port() -> int:
    # Docker's host port 0 is reassigned on restart. Fix the chosen port for this project.
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


def example_settings(port: str = "55432") -> dict[str, str]:
    template = EXAMPLE.read_text(encoding="utf-8")
    source = StringIO(template.replace("POSTGRES_PORT=55432", f"POSTGRES_PORT={port}"))
    settings = {}
    for name, value in dotenv_values(stream=source).items():
        if value is None:
            raise AssertionError(f"Missing value in example for {name}")
        settings[name] = value
    return settings


class DatabaseReview(unittest.TestCase):
    @classmethod
    def compose(cls, *args, expected=0):
        result = subprocess.run(
            ["docker", "compose", "-p", cls.project, "--env-file", str(EXAMPLE),
             "-f", "infra/compose.yaml", *args],
            cwd=ROOT, env=cls.env, capture_output=True, text=True, encoding="utf-8",
            timeout=120, check=False,
        )
        if result.returncode != expected:
            raise AssertionError(f"{args[0]} exited {result.returncode}\n{result.stderr[-800:]}")
        return result.stdout + result.stderr

    @classmethod
    def script(cls, name, *args, expected=0, **overrides):
        options = [part for k, v in overrides.items() for part in ("-e", f"{k}={v}")]
        return cls.compose("exec", "-T", *options, "postgres", "bash", SCRIPTS + name + ".sh",
                           *args, expected=expected)

    @classmethod
    def sql(cls, target, query):
        with psycopg.connect(host="127.0.0.1", port=cls.port, user=cls.env["POSTGRES_USER"],
                             password=cls.env["POSTGRES_PASSWORD"], dbname=cls.env["POSTGRES_DB_" + target],
                             connect_timeout=5, autocommit=True) as conn:
            cursor = conn.execute(query)
            if cursor.description:
                row = cursor.fetchone()
                if row is None:
                    raise AssertionError("Expected a result row from PostgreSQL")
                return row[0]

    @classmethod
    def migrate(cls, target, action, *args, **overrides):
        config = Config(ALEMBIC_INI, cmd_opts=Namespace(x=["target=" + target.lower()]))
        with patch.dict(os.environ, {**cls.env, **overrides}):
            action(config, *args)

    @classmethod
    def setUpClass(cls):
        cls.project = "intentshop-review-" + uuid4().hex[:12]
        cls.env = {**os.environ, **example_settings()}
        cls.env.update(POSTGRES_PORT=str(free_host_port()), POSTGRES_DB_DEV="review_dev", POSTGRES_DB_TEST="review_test",
                       PYTHON_DOTENV_DISABLED="1")
        cls.vector = os.environ.get("REVIEW_PGVECTOR") == "1"
        if cls.vector:
            cls.env["POSTGRES_IMAGE"] = "pgvector/pgvector:1.0.0-pg17-bookworm"
        cls.addClassCleanup(cls.compose, "down", "--volumes")
        cls.addClassCleanup(dispose_database_engines)
        cls.compose("up", "--wait", "--wait-timeout", "60")
        host, port = cls.compose("port", "postgres", "5432").strip().split(":")
        if host != "127.0.0.1" or port != cls.env["POSTGRES_PORT"]:
            raise AssertionError("Unexpected Docker binding")
        cls.use_host_port(port)
        for target in ("DEV", "TEST"):
            cls.migrate(target, command.upgrade, "head")

    @classmethod
    def use_host_port(cls, port):
        cls.port = int(port)
        cls.env["POSTGRES_PORT"] = str(port)
        # Exercise the template exactly as a developer changing only POSTGRES_PORT.
        values = example_settings(port)
        for target in ("DEV", "TEST"):
            for prefix in ("DATABASE_URL_", "DATABASE_MIGRATION_URL_"):
                key = prefix + target
                url = make_url(values[key])
                if url.host != "127.0.0.1" or url.port != cls.port:
                    raise AssertionError(f"Incorrect host or port in {key}")
                cls.env[key] = url.set(database=cls.env["POSTGRES_DB_" + target]).render_as_string(
                    hide_password=False)

    def test_be007_password_hash_migration_preserves_existing_users(self):
        for target in ("DEV", "TEST"):
            email = f"be007-existing-{uuid4().hex}@example.com"
            self.migrate(target, command.downgrade, "db009_session_revocation")
            with psycopg.connect(self.env["DATABASE_URL_" + target], autocommit=True) as connection:
                user_id = connection.execute(
                    "INSERT INTO users (email, role) VALUES (%s, 'buyer') RETURNING id", (email,)
                ).fetchone()[0]

            self.migrate(target, command.upgrade, "head")
            with psycopg.connect(self.env["DATABASE_URL_" + target], autocommit=True) as connection:
                row = connection.execute(
                    "SELECT id, email, password_hash FROM users WHERE email_normalized = %s",
                    (email,),
                ).fetchone()
            self.assertEqual(row, (user_id, email, None))

    def test_be007_registration_hashes_password_on_postgres(self):
        email = f"be007-{uuid4().hex}@example.com"
        password = "BE007-RAW-PASSWORD-SENTINEL-123"
        log = StringIO()

        async def exercise_registration():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    created = await client.post(
                        "/api/v1/auth/register", json={"email": email, "password": password}
                    )
                    duplicate = await client.post(
                        "/api/v1/auth/register",
                        json={"email": email.upper(), "password": "another-password"},
                    )
            return created, duplicate

        created, duplicate = asyncio.run(exercise_registration())
        self.assertEqual(created.status_code, 201)
        self.assertEqual(set(created.json()), {"id", "email", "role", "created_at"})
        self.assertEqual(created.json()["role"], "buyer")
        self.assertNotIn(password, created.text + log.getvalue())
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["error"]["code"], "EMAIL_EXISTS")
        self.assertEqual(
            duplicate.json()["error"]["request_id"], duplicate.headers["x-request-id"]
        )
        self.assertNotIn("another-password", duplicate.text + log.getvalue())

        with psycopg.connect(self.env["DATABASE_URL_TEST"], autocommit=True) as connection:
            account = connection.execute(
                "SELECT email, role, password_hash FROM users WHERE email_normalized = %s",
                (email,),
            ).fetchone()
            account_count = connection.execute(
                "SELECT count(*) FROM users WHERE email_normalized = %s", (email,)
            ).fetchone()[0]
        self.assertIsNotNone(account)
        assert account is not None
        self.assertEqual(account[0], email)
        self.assertEqual(account[1], "buyer")
        self.assertIsNotNone(account[2])
        assert account[2] is not None
        self.assertNotEqual(account[2], password)
        self.assertTrue(account[2].startswith("$argon2id$"))
        self.assertTrue(PasswordHasher().verify(account[2], password))
        self.assertEqual(account_count, 1)

    def test_be008_login_uses_generic_errors_and_creates_sessions_on_postgres(self):
        email = f"be008-{uuid4().hex}@example.com"
        password = "BE008-LOGIN-PASSWORD-SENTINEL-123"
        log = StringIO()

        async def exercise_login():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    created = await client.post(
                        "/api/v1/auth/register", json={"email": email, "password": password}
                    )
                    missing = await client.post(
                        "/api/v1/auth/login",
                        json={"email": f"missing-{uuid4().hex}@example.com", "password": password},
                    )
                    incorrect = await client.post(
                        "/api/v1/auth/login", json={"email": email, "password": "wrong-password"}
                    )
                    with psycopg.connect(self.env["DATABASE_URL_TEST"], autocommit=True) as db:
                        sessions_before = db.execute(
                            "SELECT count(*) FROM sessions WHERE user_id = %s",
                            (created.json()["id"],),
                        ).fetchone()[0]
                    http_login = await client.post(
                        "/api/v1/auth/login", json={"email": email, "password": password}
                    )

                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="https://testserver",
                    headers={"origin": "https://testserver"},
                ) as secure_client:
                    https_login = await secure_client.post(
                        "/api/v1/auth/login", json={"email": email, "password": password}
                    )
            return created, missing, incorrect, http_login, https_login, sessions_before

        created, missing, incorrect, http_login, https_login, sessions_before = asyncio.run(
            exercise_login()
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(sessions_before, 0)
        self.assertEqual(missing.status_code, 401)
        self.assertEqual(missing.json()["error"]["code"], "INVALID_CREDENTIALS")
        self.assertEqual(missing.status_code, incorrect.status_code)
        self.assertEqual(missing.json()["error"]["code"], incorrect.json()["error"]["code"])
        self.assertEqual(
            missing.json()["error"]["message"], incorrect.json()["error"]["message"]
        )
        self.assertEqual(missing.json()["error"]["retryable"], incorrect.json()["error"]["retryable"])
        self.assertNotIn("set-cookie", missing.headers)
        self.assertNotIn("set-cookie", incorrect.headers)
        self.assertNotIn(password, missing.text + incorrect.text + log.getvalue())

        self.assertEqual(http_login.status_code, 200)
        self.assertEqual(http_login.json(), {"authenticated": True})
        self.assertNotIn(password, http_login.text + log.getvalue())
        http_cookie = http_login.headers["set-cookie"]
        https_cookie = https_login.headers["set-cookie"]
        self.assertIn("httponly", http_cookie.lower())
        self.assertIn("samesite=lax", http_cookie.lower())
        self.assertNotIn("secure", http_cookie.lower())
        self.assertIn("secure", https_cookie.lower())
        self.assertEqual(https_login.status_code, 200)
        cookie_ids = {
            http_login.cookies[SESSION_COOKIE_NAME],
            https_login.cookies[SESSION_COOKIE_NAME],
        }
        self.assertEqual(len(cookie_ids), 2)

        with psycopg.connect(self.env["DATABASE_URL_TEST"], autocommit=True) as connection:
            rows = connection.execute(
                "SELECT s.id, s.user_id, s.expires_at > statement_timestamp(), s.revoked_at, "
                "s.expires_at - s.created_at "
                "FROM sessions AS s JOIN users AS u ON u.id = s.user_id "
                "WHERE u.email_normalized = %s ORDER BY s.id",
                (email,),
            ).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual({str(row[0]) for row in rows}, cookie_ids)
        self.assertEqual(len({row[1] for row in rows}), 1)
        self.assertTrue(all(row[2] and row[3] is None for row in rows))
        for row in rows:
            self.assertAlmostEqual(row[4].total_seconds(), 43200, delta=5)

    def test_be008_unicode_login_and_concurrent_registration(self):
        email = f"{uuid4().hex}İ@example.com"
        password = "  Mật khẩu thử  "
        self.script("seed-identities", "test")

        async def exercise():
            api = create_app(logger=create_access_logger(StringIO()))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api),
                base_url="http://testserver",
                headers={"origin": "http://testserver"},
            ) as client:
                responses = await asyncio.gather(*(
                    client.post("/api/v1/auth/register", json={"email": e, "password": password})
                    for e in (email, email.upper())
                ))
                self.assertCountEqual([r.status_code for r in responses], [201, 409])
                created = next(r.json() for r in responses if r.status_code == 201)
                conflict = next(r.json() for r in responses if r.status_code == 409)
                self.assertEqual(conflict["error"]["code"], "EMAIL_EXISTS")
                for name in ("buyer-a", "buyer-b", "admin"):
                    rejected = await client.post(
                        "/api/v1/auth/login",
                        json={"email": f"{name}@intentshop.invalid", "password": password},
                    )
                    self.assertEqual(rejected.status_code, 401)
                    self.assertEqual(rejected.json()["error"]["code"], "INVALID_CREDENTIALS")
                    self.assertNotIn("set-cookie", rejected.headers)
                logged_in = await client.post(
                    "/api/v1/auth/login", json={"email": email, "password": password}
                )
                self.assertEqual(logged_in.status_code, 200)
                self.assertEqual((await client.get("/api/v1/me")).json()["id"], created["id"])

        with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
            asyncio.run(exercise())
        with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
            self.assertEqual(db.execute(
                "SELECT count(*) FROM users WHERE email_normalized = lower(%s)", (email,)
            ).fetchone()[0], 1)

    def test_be009_me_returns_minimal_profile_and_rejects_inactive_sessions_on_postgres(self):
        email = f"be009-{uuid4().hex}@example.com"
        password = "BE009-PROFILE-PASSWORD-SENTINEL-123"
        expired_session_id = uuid4()
        revoked_session_id = uuid4()
        log = StringIO()

        async def exercise_profile():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    created = await client.post(
                        "/api/v1/auth/register", json={"email": email, "password": password}
                    )
                    login = await client.post(
                        "/api/v1/auth/login", json={"email": email, "password": password}
                    )
                    profile = await client.get("/api/v1/me")
                    with psycopg.connect(
                        self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True
                    ) as connection:
                        user_id = connection.execute(
                            "SELECT id FROM users WHERE email_normalized = %s", (email.lower(),)
                        ).fetchone()[0]
                        connection.execute(
                            "INSERT INTO sessions (id, user_id, expires_at) "
                            "VALUES (%s, %s, statement_timestamp() - interval '1 second')",
                            (expired_session_id, user_id),
                        )
                        connection.execute(
                            "INSERT INTO sessions (id, user_id, expires_at, revoked_at) "
                            "VALUES (%s, %s, statement_timestamp() + interval '1 hour', "
                            "statement_timestamp())",
                            (revoked_session_id, user_id),
                        )

                    client.cookies.clear()
                    missing = await client.get("/api/v1/me")
                    client.cookies.set(SESSION_COOKIE_NAME, "not-a-session-uuid")
                    malformed = await client.get("/api/v1/me")
                    client.cookies.set(SESSION_COOKIE_NAME, str(uuid4()))
                    unknown = await client.get("/api/v1/me")

                    client.cookies.set(SESSION_COOKIE_NAME, str(expired_session_id))
                    expired = await client.get("/api/v1/me")
                    self.assertEqual((await client.post("/api/v1/auth/logout")).status_code, 204)
                    client.cookies.set(SESSION_COOKIE_NAME, str(revoked_session_id))
                    revoked = await client.get("/api/v1/me")
            return created, login, profile, missing, malformed, unknown, expired, revoked

        created, login, profile, missing, malformed, unknown, expired, revoked = asyncio.run(
            exercise_profile()
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(login.status_code, 200)
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(
            set(profile.json()),
            {"id", "email", "role"},
        )
        self.assertEqual(
            profile.json(),
            {"id": created.json()["id"], "email": email, "role": "buyer"},
        )
        self.assertEqual(profile.headers["cache-control"], "no-store")
        self.assertTrue(profile.headers.get("x-request-id"))
        self.assertNotIn(login.cookies[SESSION_COOKIE_NAME], profile.text + log.getvalue())
        with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
            self.assertIsNone(db.execute(
                "SELECT revoked_at FROM sessions WHERE id = %s", (expired_session_id,)
            ).fetchone()[0])
        self.assertNotIn(password, profile.text + log.getvalue())
        for response in (missing, malformed, unknown, expired, revoked):
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"]["code"], "UNAUTHENTICATED")
            self.assertEqual(
                response.json()["error"]["request_id"], response.headers["x-request-id"]
            )

    def test_be010_logout_revokes_session_and_cannot_restore_it_on_postgres(self):
        log = StringIO()
        first = {"email": f"a-{uuid4().hex}@example.com", "password": "BE010-SENTINEL-A"}
        second = {"email": f"b-{uuid4().hex}@example.com", "password": "BE010-SENTINEL-B"}
        logout = "/api/v1/auth/logout"

        def check_logout(response, *, secure=False):
            self.assertEqual((response.status_code, response.content), (204, b""))
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertTrue(response.headers.get("x-request-id"))
            cookie = response.headers["set-cookie"].lower()
            for part in ("max-age=0", "httponly", "samesite=lax", "path=/"):
                self.assertIn(part, cookie)
            self.assertEqual("secure" in cookie, secure)

        async def exercise_logout(db):
            api = create_app(logger=create_access_logger(log))
            transport = httpx.ASGITransport(app=api)
            async with (
                httpx.AsyncClient(
                    transport=transport,
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client,
                httpx.AsyncClient(
                    transport=transport,
                    base_url="https://testserver",
                    headers={"origin": "https://testserver"},
                ) as other,
            ):
                for data in (first, second):
                    created = await client.post("/api/v1/auth/register", json=data)
                    self.assertEqual(created.status_code, 201)
                for device in (client, other):
                    login = await device.post("/api/v1/auth/login", json=first)
                    self.assertEqual(login.status_code, 200)
                    self.assertEqual((await device.get("/api/v1/me")).json()["email"], first["email"])
                original = client.cookies[SESSION_COOKIE_NAME]
                independent = other.cookies[SESSION_COOKIE_NAME]
                self.assertNotEqual(original, independent)
                old_cookie = {"cookie": f"{SESSION_COOKIE_NAME}={original}"}

                def revocation():
                    return db.execute(
                        "SELECT revoked_at FROM sessions WHERE id = %s", (UUID(original),)
                    ).fetchone()[0]

                self.assertIsNone(revocation())
                check_logout(await client.post(logout))
                self.assertNotIn(SESSION_COOKIE_NAME, client.cookies)
                revoked_at = revocation()
                self.assertIsNotNone(revoked_at)
                self.assertEqual((await client.get("/api/v1/me")).status_code, 401)
                check_logout(await client.post(logout, headers=old_cookie))
                self.assertEqual(revocation(), revoked_at)
                denied = await client.get("/api/v1/me", headers=old_cookie)
                self.assertEqual(denied.status_code, 401)
                self.assertEqual(denied.json()["error"]["code"], "UNAUTHENTICATED")
                check_logout(await client.post(logout))
                check_logout(await client.post(logout, headers={"cookie": f"{SESSION_COOKIE_NAME}=bad"}))

                # Reuse the first cookie jar for B. A's other device stays signed in.
                self.assertEqual((await client.post("/api/v1/auth/login", json=second)).status_code, 200)
                profile_b, profile_a = await asyncio.gather(
                    client.get("/api/v1/me"), other.get("/api/v1/me")
                )
                self.assertEqual(profile_b.json()["email"], second["email"])
                self.assertEqual(profile_a.json()["email"], first["email"])
                self.assertNotEqual(profile_b.json()["id"], profile_a.json()["id"])
                self.assertNotIn(first["email"], profile_b.text)
                headers = {"cookie": f"{SESSION_COOKIE_NAME}={independent}"}
                for response in await asyncio.gather(
                    other.post(logout, headers=headers), other.post(logout, headers=headers)
                ):
                    check_logout(response, secure=True)
                self.assertEqual((await other.get("/api/v1/me", headers=headers)).status_code, 401)
                self.assertEqual((await client.get("/api/v1/me")).json(), profile_b.json())
                rows = db.execute(
                    "SELECT count(*), count(revoked_at) FROM sessions WHERE user_id = %s",
                    (profile_a.json()["id"],),
                ).fetchone()
                self.assertEqual(rows, (2, 2))
                for private in (*first.values(), *second.values(), original, independent):
                    self.assertNotIn(private, log.getvalue())

        with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
            with psycopg.connect(self.env["DATABASE_URL_TEST"], autocommit=True) as db:
                asyncio.run(exercise_logout(db))

    def test_be011_always_secure_cookie_survives_http_proxy_and_role_matrix_on_postgres(self):
        password = "BE011-ROLE-MATRIX-PASSWORD"
        accounts = [
            {"email": f"buyer-a-{uuid4().hex}@example.com", "password": password, "role": "buyer"},
            {"email": f"buyer-b-{uuid4().hex}@example.com", "password": password, "role": "buyer"},
            {"email": f"admin-{uuid4().hex}@example.com", "password": password, "role": "admin"},
        ]
        log = StringIO()

        async def exercise():
            api = create_app(logger=create_access_logger(log))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api),
                base_url="http://testserver",
                headers={"origin": "http://testserver"},
            ) as client:
                guest = await client.get("/api/v1/me")
                self.assertEqual(guest.status_code, 401)
                created = []
                for account in accounts:
                    response = await client.post(
                        "/api/v1/auth/register",
                        json={"email": account["email"], "password": account["password"]},
                    )
                    self.assertEqual(response.status_code, 201, response.text)
                    created.append(response.json())

                with psycopg.connect(
                    self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True
                ) as connection:
                    connection.execute(
                        "UPDATE users SET role = 'admin' WHERE id = %s", (created[2]["id"],)
                    )

                issued = []
                for account in accounts:
                    login = await client.post(
                        "/api/v1/auth/login",
                        json={"email": account["email"], "password": account["password"]},
                    )
                    self.assertEqual(login.status_code, 200, login.text)
                    cookie = login.headers["set-cookie"].lower()
                    for attribute in ("secure", "httponly", "samesite=lax", "path=/"):
                        self.assertIn(attribute, cookie)
                    session_id = login.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
                    headers = {"cookie": f"{SESSION_COOKIE_NAME}={session_id}"}
                    profile = await client.get("/api/v1/me", headers=headers)
                    self.assertEqual(profile.status_code, 200, profile.text)
                    self.assertEqual(
                        profile.json(),
                        {"id": created[accounts.index(account)]["id"],
                         "email": account["email"], "role": account["role"]},
                    )
                    logout = await client.post("/api/v1/auth/logout", headers=headers)
                    self.assertEqual((logout.status_code, logout.content), (204, b""))
                    cleared = logout.headers["set-cookie"].lower()
                    for attribute in ("secure", "httponly", "samesite=lax", "path=/", "max-age=0"):
                        self.assertIn(attribute, cleared)
                    self.assertEqual(
                        (await client.get("/api/v1/me", headers=headers)).status_code, 401
                    )
                    issued.append(UUID(session_id))
            return issued

        with patch.dict(
            os.environ,
            {**self.env, "INTENTSHOP_DB_TARGET": "test", SESSION_COOKIE_SECURE_ENV: "always"},
        ):
            issued = asyncio.run(exercise())

        with psycopg.connect(self.env["DATABASE_URL_TEST"]) as connection:
            rows = connection.execute(
                "SELECT id, revoked_at IS NOT NULL FROM sessions WHERE id = ANY(%s)",
                (issued,),
            ).fetchall()
        self.assertEqual(len(rows), len(accounts))
        self.assertEqual({row[0] for row in rows}, set(issued))
        self.assertTrue(all(row[1] for row in rows))
        for private in (password, *(account["email"] for account in accounts), *(str(i) for i in issued)):
            self.assertNotIn(private, log.getvalue())

    def test_be012_auth_writes_reject_invalid_origin_before_postgres_changes(self):
        credentials = {"email": f"be012-{uuid4().hex}@example.com", "password": "BE012-CSRF-SECRET"}
        log = StringIO()

        async def exercise():
            api = create_app(logger=create_access_logger(log))
            transport = httpx.ASGITransport(app=api)
            async with (
                httpx.AsyncClient(transport=transport, base_url="http://testserver") as no_origin,
                httpx.AsyncClient(
                    transport=transport,
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as same_origin,
            ):
                for response in (
                    await no_origin.post("/api/v1/auth/register", json=credentials),
                    await no_origin.post(
                        "/api/v1/auth/register",
                        json=credentials,
                        headers={"origin": "http://testserver?"},
                    ),
                    await no_origin.post(
                        "/api/v1/auth/register",
                        json=credentials,
                        headers={"origin": "https://attacker.example"},
                    ),
                ):
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()["error"]["code"], "CSRF_VALIDATION_FAILED")
                    self.assertNotIn("set-cookie", response.headers)
                with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                    self.assertEqual(db.execute(
                        "SELECT count(*) FROM users WHERE email_normalized = lower(%s)",
                        (credentials["email"],),
                    ).fetchone()[0], 0)

                created = await same_origin.post("/api/v1/auth/register", json=credentials)
                self.assertEqual(created.status_code, 201, created.text)
                for response in (
                    await no_origin.post("/api/v1/auth/login", json=credentials),
                    await no_origin.post(
                        "/api/v1/auth/login",
                        json=credentials,
                        headers={"origin": "http://testserver#"},
                    ),
                    await no_origin.post(
                        "/api/v1/auth/login",
                        json=credentials,
                        headers={"origin": "https://attacker.example"},
                    ),
                ):
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()["error"]["code"], "CSRF_VALIDATION_FAILED")
                    self.assertNotIn("set-cookie", response.headers)
                with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                    self.assertEqual(db.execute(
                        "SELECT count(*) FROM sessions WHERE user_id = %s",
                        (created.json()["id"],),
                    ).fetchone()[0], 0)

                login = await same_origin.post("/api/v1/auth/login", json=credentials)
                self.assertEqual(login.status_code, 200, login.text)
                session_id = login.cookies[SESSION_COOKIE_NAME]
                cookie_header = {"cookie": f"{SESSION_COOKIE_NAME}={session_id}"}
                denied_logouts = (
                    await no_origin.post("/api/v1/auth/logout", headers=cookie_header),
                    await no_origin.post(
                        "/api/v1/auth/logout", headers={**cookie_header, "origin": "http://testserver:"}
                    ),
                    await no_origin.post(
                        "/api/v1/auth/logout",
                        headers={**cookie_header, "origin": "https://attacker.example"},
                    ),
                )
                for response in denied_logouts:
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()["error"]["code"], "CSRF_VALIDATION_FAILED")
                    self.assertNotIn("set-cookie", response.headers)
                self.assertEqual((await same_origin.get("/api/v1/me")).status_code, 200)
                with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                    revoked_at = db.execute(
                        "SELECT revoked_at FROM sessions WHERE id = %s", (UUID(session_id),)
                    ).fetchone()[0]
                self.assertIsNone(revoked_at)
                logout = await same_origin.post("/api/v1/auth/logout")
                self.assertEqual((logout.status_code, logout.content), (204, b""))
                self.assertEqual((await same_origin.get("/api/v1/me")).status_code, 401)

        with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
            asyncio.run(exercise())
        self.assertNotIn(credentials["email"], log.getvalue())
        self.assertNotIn(credentials["password"], log.getvalue())

    def test_be013_login_attempts_return_retry_after_and_recover_on_postgres(self):
        credentials = {"email": f"be013-{uuid4().hex}@example.com", "password": "BE013-CORRECT-PASSWORD"}
        now = [100.0]
        limiter = LoginAttemptLimiter(clock=lambda: now[0])
        log = StringIO()

        async def exercise():
            api = create_app(logger=create_access_logger(log))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api),
                base_url="http://testserver",
                headers={"origin": "http://testserver"},
            ) as client:
                created = await client.post("/api/v1/auth/register", json=credentials)
                self.assertEqual(created.status_code, 201, created.text)
                user_id = created.json()["id"]

                with patch("app.api.v1.auth.login_attempt_limiter", limiter):
                    for _ in range(5):
                        failed = await client.post(
                            "/api/v1/auth/login",
                            json={"email": credentials["email"], "password": "BE013-WRONG-PASSWORD"},
                        )
                        self.assertEqual(failed.status_code, 401)
                    blocked = await client.post("/api/v1/auth/login", json=credentials)
                    self.assertEqual(blocked.status_code, 429)
                    self.assertEqual(blocked.headers["retry-after"], "900")
                    self.assertEqual(blocked.json()["error"]["code"], "RATE_LIMITED")
                    self.assertTrue(blocked.json()["error"]["retryable"])
                    self.assertNotIn("set-cookie", blocked.headers)
                    with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                        self.assertEqual(db.execute(
                            "SELECT count(*) FROM sessions WHERE user_id = %s", (user_id,)
                        ).fetchone()[0], 0)

                    now[0] += 900
                    recovered = await client.post("/api/v1/auth/login", json=credentials)
                    self.assertEqual(recovered.status_code, 200, recovered.text)
                    profile = await client.get("/api/v1/me")
                    self.assertEqual(profile.status_code, 200)
                    self.assertEqual(profile.json()["email"], credentials["email"])
            return user_id

        with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
            user_id = asyncio.run(exercise())
        with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
            self.assertEqual(db.execute(
                "SELECT count(*) FROM sessions WHERE user_id = %s", (user_id,)
            ).fetchone()[0], 1)
        self.assertNotIn(credentials["email"], log.getvalue())
        self.assertNotIn(credentials["password"], log.getvalue())

    def test_be013_limit_matches_database_email_normalization(self):
        credentials = {"email": f"{uuid4().hex}AΣ@example.com", "password": "BE013-local-only"}
        with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
            normalized = db.execute("SELECT lower(%s)", (credentials["email"],)).fetchone()[0]

        async def exercise():
            api = create_app(logger=create_access_logger(StringIO()))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api),
                base_url="http://testserver",
                headers={"origin": "http://testserver"},
            ) as client:
                created = await client.post("/api/v1/auth/register", json=credentials)
                self.assertEqual(created.status_code, 201)
                failed = await client.post(
                    "/api/v1/auth/login", json={**credentials, "password": "wrong"}
                )
                self.assertEqual(failed.status_code, 401)
                blocked = await client.post(
                    "/api/v1/auth/login", json={**credentials, "email": normalized}
                )
                self.assertEqual(blocked.status_code, 429)
                self.assertNotIn("set-cookie", blocked.headers)

        with (
            patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}),
            patch("app.api.v1.auth.login_attempt_limiter", LoginAttemptLimiter(limit=1)),
        ):
            asyncio.run(exercise())

    def test_be014_admin_access_check_uses_database_role_on_postgres(self):
        password = "BE014-ROLE-MATRIX-PASSWORD"
        accounts = [
            {"email": f"be014-buyer-a-{uuid4().hex}@example.com", "password": password},
            {"email": f"be014-buyer-b-{uuid4().hex}@example.com", "password": password},
            {"email": f"be014-admin-{uuid4().hex}@example.com", "password": password},
        ]
        log = StringIO()

        async def exercise():
            api = create_app(logger=create_access_logger(log))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api),
                base_url="http://testserver",
                headers={"origin": "http://testserver"},
            ) as client:
                guest = await client.get("/api/v1/admin/access-check")
                self.assertEqual(guest.status_code, 401)
                self.assertEqual(guest.json()["error"]["code"], "UNAUTHENTICATED")

                created = []
                for account in accounts:
                    response = await client.post("/api/v1/auth/register", json=account)
                    self.assertEqual(response.status_code, 201, response.text)
                    created.append(response.json())

                with psycopg.connect(
                    self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True
                ) as owner:
                    owner.execute(
                        "UPDATE users SET role = 'admin' WHERE id = %s", (created[2]["id"],)
                    )

                for index, (account, expected_role) in enumerate(
                    zip(accounts, ("buyer", "buyer", "admin"), strict=True)
                ):
                    login = await client.post("/api/v1/auth/login", json=account)
                    self.assertEqual(login.status_code, 200, login.text)
                    session_id = login.cookies[SESSION_COOKIE_NAME]
                    headers = {
                        "cookie": f"{SESSION_COOKIE_NAME}={session_id}",
                        "x-user-role": "admin",
                    }
                    profile = await client.get("/api/v1/me", headers=headers)
                    self.assertEqual(profile.status_code, 200, profile.text)
                    self.assertEqual(profile.json()["role"], expected_role)

                    access = await client.get("/api/v1/admin/access-check", headers=headers)
                    if index == 2:
                        self.assertEqual(access.status_code, 200, access.text)
                        self.assertEqual(access.json(), {"authorized": True, "role": "admin"})
                        with psycopg.connect(
                            self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True
                        ) as owner:
                            owner.execute(
                                "UPDATE users SET role = 'buyer' WHERE id = %s", (created[2]["id"],)
                            )
                        demoted = await client.get("/api/v1/admin/access-check", headers=headers)
                        self.assertEqual(demoted.status_code, 403)
                        self.assertEqual(demoted.json()["error"]["code"], "FORBIDDEN")
                        current = await client.get("/api/v1/me", headers=headers)
                        self.assertEqual(current.json()["role"], "buyer")
                    else:
                        self.assertEqual(access.status_code, 403)
                        self.assertEqual(access.json()["error"]["code"], "FORBIDDEN")
            return [UUID(entry["id"]) for entry in created]

        with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
            user_ids = asyncio.run(exercise())
        with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM sessions WHERE user_id = ANY(%s)", (user_ids,)
                ).fetchone()[0],
                3,
            )
        for account in accounts:
            self.assertNotIn(account["email"], log.getvalue())
            self.assertNotIn(account["password"], log.getvalue())

    def test_be015_registration_rejects_role_override_on_postgres(self):
        credentials = {
            "email": f"be015-{uuid4().hex}@example.com",
            "password": "BE015-REGISTRATION-SECRET",
        }
        log = StringIO()

        async def exercise():
            api = create_app(logger=create_access_logger(log))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api),
                base_url="http://testserver",
                headers={"origin": "http://testserver"},
            ) as client:
                guest = await client.get("/api/v1/admin/access-check")
                self.assertEqual(guest.status_code, 401)

                attempted = await client.post(
                    "/api/v1/auth/register", json={**credentials, "role": "admin"}
                )
                self.assertEqual(attempted.status_code, 422)
                self.assertEqual(attempted.json()["error"]["code"], "VALIDATION_ERROR")
                self.assertEqual(
                    attempted.json()["error"]["fields"],
                    [{"path": "/", "code": "INVALID_FIELD"}],
                )
                self.assertNotIn("set-cookie", attempted.headers)
                with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                    self.assertEqual(
                        db.execute(
                            "SELECT count(*) FROM users WHERE email_normalized = lower(%s)",
                            (credentials["email"],),
                        ).fetchone()[0],
                        0,
                    )

                created = await client.post("/api/v1/auth/register", json=credentials)
                self.assertEqual(created.status_code, 201, created.text)
                self.assertEqual(created.json()["role"], "buyer")
                login = await client.post("/api/v1/auth/login", json=credentials)
                self.assertEqual(login.status_code, 200, login.text)
                profile = await client.get("/api/v1/me")
                self.assertEqual(profile.status_code, 200)
                self.assertEqual(profile.json()["role"], "buyer")
                denied = await client.get("/api/v1/admin/access-check")
                self.assertEqual(denied.status_code, 403)
                self.assertEqual(denied.json()["error"]["code"], "FORBIDDEN")
            return UUID(created.json()["id"])

        with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
            user_id = asyncio.run(exercise())
        with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
            self.assertEqual(
                db.execute("SELECT role FROM users WHERE id = %s", (user_id,)).fetchone()[0],
                "buyer",
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM sessions WHERE user_id = %s", (user_id,)).fetchone()[0],
                1,
            )
        self.assertNotIn(credentials["email"], log.getvalue())
        self.assertNotIn(credentials["password"], log.getvalue())

    def test_be016_admin_product_list_includes_hidden_rows_on_postgres(self):
        suffix = uuid4().hex[:12]
        category_codes = ("laptop", "mouse")
        sku_values = [f"BE016-{suffix}-{index}" for index in range(3)]
        admin_email = f"be016-admin-{suffix}@example.com"
        buyer_email = f"be016-buyer-{suffix}@example.com"
        admin_session_id, buyer_session_id = uuid4(), uuid4()
        log = StringIO()

        category_ids = {}
        created_category_ids = []
        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            for category_code in category_codes:
                category_row = db.execute(
                    "INSERT INTO categories (code) VALUES (%s) "
                    "ON CONFLICT (code) DO NOTHING RETURNING id",
                    (category_code,),
                ).fetchone()
                category_id = (
                    category_row[0]
                    if category_row is not None
                    else db.execute(
                        "SELECT id FROM categories WHERE code = %s", (category_code,)
                    ).fetchone()[0]
                )
                category_ids[category_code] = category_id
                if category_row is not None:
                    created_category_ids.append(category_id)
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            buyer_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'buyer') RETURNING id",
                (buyer_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour'), "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id, buyer_session_id, buyer_id),
            )
            product_ids = []
            for index, sku in enumerate(sku_values):
                product_id = db.execute(
                    "INSERT INTO products "
                    "(category_id, sku, name, price_vnd, active, source, is_synthetic, requires_port) "
                    "VALUES (%s, %s, %s, %s, %s, 'BE-016 test fixture', true, %s) RETURNING id",
                    (
                        category_ids["mouse"] if index == 0 else category_ids["laptop"],
                        sku,
                        f"BE016 Product {index}",
                        1_000_000 + index,
                        index != 1,
                        "USB-C" if index == 0 else None,
                    ),
                ).fetchone()[0]
                product_ids.append(product_id)
            db.execute(
                "INSERT INTO laptop_specs (product_id, ram_gb, ssd_gb, gpu_type, weight_g, vram_gb, ports) "
                "VALUES (%s, 16, 512, 'integrated', 1500, 0, '[\"USB-C\"]'::json)",
                (product_ids[1],),
            )

        async def exercise():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    admin_page = await client.get(
                        "/api/v1/admin/products?page=1&page_size=2",
                        headers={"cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"},
                    )
                    buyer_page = await client.get(
                        "/api/v1/admin/products",
                        headers={"cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}", "x-user-role": "admin"},
                    )

                    # Commit a separate draft immediately after the first catalog query.
                    def add_draft(connection, cursor, statement, parameters, context, many):
                        if "FROM products" not in statement or len(sku_values) != 3:
                            return
                        sku_values.append(f"BE016-{suffix}-3")
                        with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                            db.execute(
                                "INSERT INTO products (category_id, sku, name) "
                                "VALUES (%s, %s, 'Concurrent draft')",
                                (category_ids["mouse"], sku_values[-1]),
                            )

                    with get_session_factory()() as session:
                        engine = session.get_bind()
                    event.listen(engine, "after_cursor_execute", add_draft)
                    admin = {"cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"}
                    try:
                        during = await client.get("/api/v1/admin/products", headers=admin)
                    finally:
                        event.remove(engine, "after_cursor_execute", add_draft)
                    after = await client.get("/api/v1/admin/products", headers=admin)
            return admin_page, buyer_page, during, after

        try:
            admin_page, buyer_page, during, after = asyncio.run(exercise())
            self.assertEqual(admin_page.status_code, 200, admin_page.text)
            self.assertEqual(admin_page.headers["cache-control"], "no-store")
            self.assertEqual(admin_page.json()["total"], 3)
            self.assertEqual([item["sku"] for item in admin_page.json()["items"]], sku_values[:2])
            accessory = admin_page.json()["items"][0]
            self.assertIsNone(accessory["specifications"])
            self.assertEqual(accessory["category_code"], "mouse")
            self.assertEqual(accessory["requires_port"], "USB-C")
            self.assertEqual(accessory["source"], "BE-016 test fixture")
            self.assertTrue(accessory["is_synthetic"])
            hidden = admin_page.json()["items"][1]
            self.assertFalse(hidden["active"])
            self.assertEqual(hidden["specifications"]["ram_gb"], 16)
            self.assertEqual(hidden["specifications"]["ports"], ["USB-C"])
            self.assertEqual(buyer_page.status_code, 403)
            self.assertEqual(buyer_page.json()["error"]["code"], "FORBIDDEN")
            for page, count in ((during, 3), (after, 4)):
                self.assertEqual(page.status_code, 200, page.text)
                self.assertEqual(page.json()["total"], count)
                self.assertEqual([row["sku"] for row in page.json()["items"]], sku_values[:count])
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute(
                    "DELETE FROM laptop_specs WHERE product_id IN "
                    "(SELECT id FROM products WHERE sku = ANY(%s))",
                    (sku_values,),
                )
                db.execute("DELETE FROM products WHERE sku = ANY(%s)", (sku_values,))
                db.execute("DELETE FROM sessions WHERE id = ANY(%s)", ([admin_session_id, buyer_session_id],))
                db.execute("DELETE FROM users WHERE id = ANY(%s)", ([admin_id, buyer_id],))
                if created_category_ids:
                    db.execute("DELETE FROM categories WHERE id = ANY(%s)", (created_category_ids,))
        self.assertNotIn(admin_email, log.getvalue())
        self.assertNotIn(buyer_email, log.getvalue())

    def test_be017_create_draft_is_atomic_and_does_not_create_inventory_on_postgres(self):
        suffix = uuid4().hex[:12]
        sku = f"BE017-DRAFT-{suffix}"
        admin_email = f"be017-admin-{suffix}@example.com"
        buyer_email = f"be017-buyer-{suffix}@example.com"
        admin_session_id, buyer_session_id = uuid4(), uuid4()
        log = StringIO()

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            category_row = db.execute(
                "INSERT INTO categories (code) VALUES ('laptop') "
                "ON CONFLICT (code) DO NOTHING RETURNING id"
            ).fetchone()
            category_created = category_row is not None
            category_id = (
                category_row[0]
                if category_row is not None
                else db.execute("SELECT id FROM categories WHERE code = 'laptop'").fetchone()[0]
            )
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            buyer_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'buyer') RETURNING id",
                (buyer_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour'), "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id, buyer_session_id, buyer_id),
            )

        payload = {
            "sku": sku,
            "name": "BE017 Postgres draft",
            "category_code": "laptop",
            "specifications": {
                "ram_gb": 32,
                "ssd_gb": 1024,
                "gpu_type": "discrete",
                "vram_gb": 8,
                "weight_g": 1800,
                "ports": ["USB-A", "USB-C"],
            },
        }

        async def exercise():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    admin_headers = {
                        "cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"
                    }
                    buyer_headers = {
                        "cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}",
                        "x-user-role": "admin",
                    }
                    for invalid in (
                        {"source": "V3 Appendix C", "is_synthetic": False},
                        {"specifications": {"weight_g": 2**31}},
                    ):
                        rejected = await client.post(
                            "/api/v1/admin/products",
                            json={**payload, **invalid},
                            headers=admin_headers,
                        )
                        self.assertEqual(rejected.status_code, 422, rejected.text)
                        self.assertEqual(rejected.json()["error"]["code"], "VALIDATION_ERROR")
                    create_attempts = await asyncio.gather(
                        client.post(
                            "/api/v1/admin/products", json=payload, headers=admin_headers
                        ),
                        client.post(
                            "/api/v1/admin/products", json=payload, headers=admin_headers
                        ),
                    )
                    denied = await client.post(
                        "/api/v1/admin/products",
                        json={**payload, "sku": sku + "-BUYER"},
                        headers=buyer_headers,
                    )
            return create_attempts, denied

        product_id = None
        try:
            create_attempts, denied = asyncio.run(exercise())
            self.assertCountEqual([item.status_code for item in create_attempts], [201, 409])
            created = next(item for item in create_attempts if item.status_code == 201)
            duplicate = next(item for item in create_attempts if item.status_code == 409)
            self.assertEqual(created.status_code, 201, created.text)
            self.assertFalse(created.json()["active"])
            self.assertEqual(created.json()["price_vnd"], 0)
            self.assertEqual(created.json()["specifications"]["vram_gb"], 8)
            self.assertEqual(created.json()["specifications"]["ports"], ["USB-A", "USB-C"])
            self.assertEqual(duplicate.status_code, 409)
            self.assertEqual(duplicate.json()["error"]["code"], "SKU_EXISTS")
            self.assertEqual(denied.status_code, 403)
            product_id = UUID(created.json()["id"])
            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                row = db.execute(
                    "SELECT p.active, p.price_vnd, p.version, s.ram_gb, s.ssd_gb, s.vram_gb "
                    "FROM products p JOIN laptop_specs s ON s.product_id = p.id WHERE p.id = %s",
                    (product_id,),
                ).fetchone()
                self.assertEqual(row, (False, 0, 1, 32, 1024, 8))
                self.assertEqual(
                    db.execute("SELECT count(*) FROM products WHERE sku = %s", (sku,)).fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute("SELECT count(*) FROM inventory WHERE product_id = %s", (product_id,)).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM products WHERE sku = %s", (sku + "-BUYER",)
                    ).fetchone()[0],
                    0,
                )
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                if product_id is not None:
                    db.execute("DELETE FROM inventory WHERE product_id = %s", (product_id,))
                    db.execute("DELETE FROM laptop_specs WHERE product_id = %s", (product_id,))
                    db.execute("DELETE FROM products WHERE id = %s", (product_id,))
                db.execute(
                    "DELETE FROM sessions WHERE id = ANY(%s)",
                    ([admin_session_id, buyer_session_id],),
                )
                db.execute("DELETE FROM users WHERE id = ANY(%s)", ([admin_id, buyer_id],))
                if category_created:
                    db.execute("DELETE FROM categories WHERE id = %s", (category_id,))
        self.assertNotIn(admin_email, log.getvalue())
        self.assertNotIn(buyer_email, log.getvalue())

    def test_be018_simultaneous_tabs_only_one_versioned_update_succeeds_on_postgres(self):
        self._check_be018_race(existing_specs=True)

    def test_be018_simultaneous_first_specs_return_version_conflict_on_postgres(self):
        self._check_be018_race(existing_specs=False)

    def _check_be018_race(self, *, existing_specs):
        suffix = uuid4().hex[:12]
        sku = f"BE018-VERSION-{suffix}"
        admin_email = f"be018-admin-{suffix}@example.com"
        session_id = uuid4()
        log = StringIO()

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            category_row = db.execute(
                "INSERT INTO categories (code) VALUES ('laptop') "
                "ON CONFLICT (code) DO NOTHING RETURNING id"
            ).fetchone()
            category_created = category_row is not None
            category_id = (
                category_row[0]
                if category_row is not None
                else db.execute("SELECT id FROM categories WHERE code = 'laptop'").fetchone()[0]
            )
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (session_id, admin_id),
            )
            product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE018 version fixture', 0, false, 'BE-018 test fixture', true) "
                "RETURNING id",
                (category_id, sku),
            ).fetchone()[0]
            if existing_specs:
                db.execute(
                    "INSERT INTO laptop_specs (product_id, ram_gb, ssd_gb) "
                    "VALUES (%s, 16, 512)",
                    (product_id,),
                )

        payloads = (
            {
                "expected_version": 1,
                "specifications": {
                    "ram_gb": 32,
                    "ssd_gb": 1024,
                    "gpu_type": "integrated",
                    "vram_gb": 0,
                    "weight_g": 1500,
                    "ports": ["USB-C"],
                },
            },
            {
                "expected_version": 1,
                "specifications": {
                    "ram_gb": 64,
                    "ssd_gb": 2048,
                    "gpu_type": "discrete",
                    "vram_gb": 12,
                    "weight_g": 2000,
                    "ports": ["USB-A"],
                },
            },
        )

        async def exercise():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={
                        "origin": "http://testserver",
                        "cookie": f"{SESSION_COOKIE_NAME}={session_id}",
                    },
                ) as client:
                    # Both tabs must have read version 1 before either writes.
                    ready = Barrier(2, timeout=10)
                    factory = get_session_factory()

                    def both_read(session, flush_context, instances):
                        if any(isinstance(row, Product) for row in session.dirty):
                            ready.wait()

                    event.listen(factory, "before_flush", both_read)
                    try:
                        return await asyncio.gather(
                            *(
                                client.patch(f"/api/v1/admin/products/{sku}", json=payload)
                                for payload in payloads
                            )
                        )
                    finally:
                        event.remove(factory, "before_flush", both_read)

        try:
            responses = asyncio.run(exercise())
            self.assertCountEqual([response.status_code for response in responses], [200, 409])
            winner = next(response for response in responses if response.status_code == 200)
            loser = next(response for response in responses if response.status_code == 409)
            self.assertEqual(loser.json()["error"]["code"], "VERSION_CONFLICT")
            self.assertEqual(winner.json()["version"], 2)
            self.assertEqual(winner.headers["cache-control"], "no-store")
            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                row = db.execute(
                    "SELECT p.version, s.ram_gb, s.ssd_gb, s.gpu_type, s.vram_gb, s.weight_g, s.ports "
                    "FROM products p JOIN laptop_specs s ON s.product_id = p.id WHERE p.id = %s",
                    (product_id,),
                ).fetchone()
                self.assertEqual(row[0], 2)
                self.assertEqual(row[1], winner.json()["specifications"]["ram_gb"])
                self.assertEqual(row[2], winner.json()["specifications"]["ssd_gb"])
                self.assertEqual(row[3], winner.json()["specifications"]["gpu_type"])
                self.assertEqual(row[4], winner.json()["specifications"]["vram_gb"])
                self.assertEqual(row[5], winner.json()["specifications"]["weight_g"])
                self.assertEqual(row[6], winner.json()["specifications"]["ports"])
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute("DELETE FROM inventory WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM laptop_specs WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM products WHERE id = %s", (product_id,))
                db.execute("DELETE FROM sessions WHERE id = %s", (session_id,))
                db.execute("DELETE FROM users WHERE id = %s", (admin_id,))
                if category_created:
                    db.execute("DELETE FROM categories WHERE id = %s", (category_id,))
        self.assertNotIn(admin_email, log.getvalue())

    def test_be019_publish_requires_price_and_category_on_postgres(self):
        suffix = uuid4().hex[:12]
        sku_without_price = f"BE019-NO-PRICE-{suffix}"
        sku_without_type = f"BE019-NO-TYPE-{suffix}"
        sku_publish = f"BE019-PUBLISH-{suffix}"
        admin_email = f"be019-admin-{suffix}@example.com"
        admin_session_id = uuid4()
        log = StringIO()

        category_ids = {}
        created_category_ids = []
        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            for category_code in ("laptop", ""):
                category_row = db.execute(
                    "INSERT INTO categories (code) VALUES (%s) "
                    "ON CONFLICT (code) DO NOTHING RETURNING id",
                    (category_code,),
                ).fetchone()
                category_id = (
                    category_row[0]
                    if category_row is not None
                    else db.execute(
                        "SELECT id FROM categories WHERE code = %s", (category_code,)
                    ).fetchone()[0]
                )
                category_ids[category_code] = category_id
                if category_row is not None:
                    created_category_ids.append(category_id)
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id),
            )
            product_ids = {}
            for sku, category_code in (
                (sku_without_price, "laptop"),
                (sku_without_type, ""),
                (sku_publish, "laptop"),
            ):
                product_ids[sku] = db.execute(
                    "INSERT INTO products "
                    "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                    "VALUES (%s, %s, 'BE019 publish fixture', 0, false, "
                    "'BE-019 test fixture', true) RETURNING id",
                    (category_ids[category_code], sku),
                ).fetchone()[0]

        async def exercise():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={
                        "origin": "http://testserver",
                        "cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}",
                    },
                ) as client:
                    bad_price = await client.patch(
                        f"/api/v1/admin/products/{sku_without_price}",
                        json={"expected_version": 1, "price_vnd": True, "publish": True},
                    )
                    self.assertEqual(bad_price.status_code, 422, bad_price.text)
                    self.assertEqual(bad_price.json()["error"]["code"], "VALIDATION_ERROR")
                    missing_price = await client.patch(
                        f"/api/v1/admin/products/{sku_without_price}",
                        json={"expected_version": 1, "publish": True},
                    )
                    missing_type = await client.patch(
                        f"/api/v1/admin/products/{sku_without_type}",
                        json={
                            "expected_version": 1,
                            "price_vnd": 15_000_000,
                            "publish": True,
                        },
                    )
                    published = await client.patch(
                        f"/api/v1/admin/products/{sku_publish}",
                        json={
                            "expected_version": 1,
                            "price_vnd": 15_000_000,
                            "publish": True,
                        },
                    )
            return missing_price, missing_type, published

        try:
            missing_price, missing_type, published = asyncio.run(exercise())
            for response in (missing_price, missing_type):
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["error"]["code"], "PUBLISH_REQUIREMENTS_FAILED")
            self.assertEqual(published.status_code, 200, published.text)
            self.assertTrue(published.json()["active"])
            self.assertEqual(published.json()["price_vnd"], 15_000_000)
            self.assertEqual(published.json()["version"], 2)

            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                for sku in (sku_without_price, sku_without_type):
                    self.assertEqual(
                        db.execute(
                            "SELECT active, price_vnd, version FROM products WHERE sku = %s",
                            (sku,),
                        ).fetchone(),
                        (False, 0, 1),
                    )
                self.assertEqual(
                    db.execute(
                        "SELECT active, price_vnd, version FROM products WHERE sku = %s",
                        (sku_publish,),
                    ).fetchone(),
                    (True, 15_000_000, 2),
                )
                with self.assertRaises(psycopg.errors.CheckViolation):
                    db.execute(
                        "UPDATE products SET active = true, price_vnd = 0 WHERE id = %s",
                        (product_ids[sku_without_price],),
                    )
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute("DELETE FROM inventory WHERE product_id = ANY(%s)", (list(product_ids.values()),))
                db.execute("DELETE FROM laptop_specs WHERE product_id = ANY(%s)", (list(product_ids.values()),))
                db.execute("DELETE FROM products WHERE id = ANY(%s)", (list(product_ids.values()),))
                db.execute("DELETE FROM sessions WHERE id = %s", (admin_session_id,))
                db.execute("DELETE FROM users WHERE id = %s", (admin_id,))
                if created_category_ids:
                    db.execute("DELETE FROM categories WHERE id = ANY(%s)", (created_category_ids,))
        self.assertNotIn(admin_email, log.getvalue())

    def test_be020_hides_product_but_retains_catalog_and_stock_history_on_postgres(self):
        suffix = uuid4().hex[:12]
        sku = f"BE020-HIDE-{suffix}"
        admin_email = f"be020-admin-{suffix}@example.com"
        buyer_email = f"be020-buyer-{suffix}@example.com"
        admin_session_id, buyer_session_id = uuid4(), uuid4()
        operation_key = f"BE020-HIDE-{suffix}"
        log = StringIO()

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            category_row = db.execute(
                "INSERT INTO categories (code) VALUES ('laptop') "
                "ON CONFLICT (code) DO NOTHING RETURNING id"
            ).fetchone()
            category_created = category_row is not None
            category_id = (
                category_row[0]
                if category_row is not None
                else db.execute("SELECT id FROM categories WHERE code = 'laptop'").fetchone()[0]
            )
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            buyer_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'buyer') RETURNING id",
                (buyer_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour'), "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id, buyer_session_id, buyer_id),
            )
            product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE020 hide fixture', 15000000, true, "
                "'BE-020 test fixture', true) RETURNING id",
                (category_id, sku),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO laptop_specs (product_id, ram_gb, ssd_gb) VALUES (%s, 16, 512)",
                (product_id,),
            )
            db.execute(
                "INSERT INTO inventory (product_id, stock, version) VALUES (%s, 7, 3)",
                (product_id,),
            )
            db.execute(
                "INSERT INTO stock_movements "
                "(product_id, delta, movement_type, reason, operation_key) "
                "VALUES (%s, 7, 'adjustment', 'BE-020 retained history fixture', %s)",
                (product_id, operation_key),
            )

        async def exercise():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    admin_headers = {
                        "cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"
                    }
                    hidden = await client.patch(
                        f"/api/v1/admin/products/{sku}",
                        json={"expected_version": 1, "hide": True},
                        headers=admin_headers,
                    )
                    stale = await client.patch(
                        f"/api/v1/admin/products/{sku}",
                        json={"expected_version": 1, "hide": True},
                        headers=admin_headers,
                    )
                    admin_page = await client.get(
                        "/api/v1/admin/products",
                        headers=admin_headers,
                    )
                    buyer_page = await client.get(
                        "/api/v1/admin/products",
                        headers={"cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}"},
                    )
            return hidden, stale, admin_page, buyer_page

        try:
            hidden, stale, admin_page, buyer_page = asyncio.run(exercise())
            self.assertEqual(hidden.status_code, 200, hidden.text)
            self.assertEqual(hidden.headers["cache-control"], "no-store")
            self.assertEqual((hidden.json()["sku"], hidden.json()["active"]), (sku, False))
            self.assertEqual(hidden.json()["version"], 2)
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(stale.json()["error"]["code"], "VERSION_CONFLICT")
            self.assertEqual(admin_page.status_code, 200, admin_page.text)
            retained = next(item for item in admin_page.json()["items"] if item["sku"] == sku)
            self.assertEqual((retained["active"], retained["version"]), (False, 2))
            self.assertEqual(retained["id"], str(product_id))
            self.assertEqual(retained["specifications"]["ram_gb"], 16)
            self.assertEqual(retained["specifications"]["ssd_gb"], 512)
            self.assertEqual(buyer_page.status_code, 403)
            self.assertEqual(buyer_page.json()["error"]["code"], "FORBIDDEN")

            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                self.assertEqual(
                    db.execute(
                        "SELECT sku, price_vnd, active, version FROM products WHERE id = %s",
                        (product_id,),
                    ).fetchone(),
                    (sku, 15_000_000, False, 2),
                )
                self.assertEqual(
                    db.execute(
                        "SELECT stock, version FROM inventory WHERE product_id = %s",
                        (product_id,),
                    ).fetchone(),
                    (7, 3),
                )
                self.assertEqual(
                    db.execute(
                        "SELECT operation_key, delta, movement_type, reason "
                        "FROM stock_movements WHERE product_id = %s",
                        (product_id,),
                    ).fetchall(),
                    [(operation_key, 7, "adjustment", "BE-020 retained history fixture")],
                )
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute("DELETE FROM stock_movements WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM inventory WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM laptop_specs WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM products WHERE id = %s", (product_id,))
                db.execute(
                    "DELETE FROM sessions WHERE id = ANY(%s)",
                    ([admin_session_id, buyer_session_id],),
                )
                db.execute("DELETE FROM users WHERE id = ANY(%s)", ([admin_id, buyer_id],))
                if category_created:
                    db.execute("DELETE FROM categories WHERE id = %s", (category_id,))
        self.assertNotIn(admin_email, log.getvalue())
        self.assertNotIn(buyer_email, log.getvalue())

    def test_be021_reads_inventory_balance_and_history_on_postgres(self):
        suffix = uuid4().hex[:12]
        sku = f"BE021-STOCK-{suffix}"
        draft_sku = f"BE021-DRAFT-{suffix}"
        admin_email = f"be021-admin-{suffix}@example.com"
        buyer_email = f"be021-buyer-{suffix}@example.com"
        admin_session_id, buyer_session_id = uuid4(), uuid4()
        operation_keys = [f"BE021-OPEN-{suffix}", f"BE021-ADJUST-{suffix}"]
        log = StringIO()

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            category_row = db.execute(
                "INSERT INTO categories (code) VALUES ('laptop') "
                "ON CONFLICT (code) DO NOTHING RETURNING id"
            ).fetchone()
            category_created = category_row is not None
            category_id = (
                category_row[0]
                if category_row is not None
                else db.execute("SELECT id FROM categories WHERE code = 'laptop'").fetchone()[0]
            )
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            buyer_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'buyer') RETURNING id",
                (buyer_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour'), "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id, buyer_session_id, buyer_id),
            )
            product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE021 inventory fixture', 15000000, false, "
                "'BE-021 test fixture', true) RETURNING id",
                (category_id, sku),
            ).fetchone()[0]
            draft_product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE021 draft fixture', 0, false, "
                "'BE-021 test fixture', true) RETURNING id",
                (category_id, draft_sku),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO inventory (product_id, stock, version) VALUES (%s, 3, 1)",
                (product_id,),
            )
            older, newer = datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(seconds=1)
            for delta, reason, operation_key, created_at in (
                (5, "BE-021 opening stock", operation_keys[0], older),
                (-2, "BE-021 correction", operation_keys[1], newer),
            ):
                db.execute(
                    "INSERT INTO stock_movements "
                    "(product_id, delta, movement_type, reason, operation_key, created_at) "
                    "VALUES (%s, %s, 'adjustment', %s, %s, %s)",
                    (product_id, delta, reason, operation_key, created_at),
                )

        async def exercise():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    path = f"/api/v1/admin/inventory/{sku}"
                    detail = await client.get(
                        path,
                        headers={"cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"},
                    )
                    draft = await client.get(
                        f"/api/v1/admin/inventory/{draft_sku}",
                        headers={"cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"},
                    )
                    unknown = await client.get(
                        f"/api/v1/admin/inventory/BE021-MISSING-{suffix}",
                        headers={"cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"},
                    )
                    guest = await client.get(path)
                    buyer = await client.get(
                        path,
                        headers={"cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}"},
                    )
            return detail, draft, unknown, guest, buyer

        try:
            detail, draft, unknown, guest, buyer = asyncio.run(exercise())
            self.assertEqual(detail.status_code, 200, detail.text)
            self.assertEqual(detail.headers["cache-control"], "no-store")
            body = detail.json()
            self.assertEqual(body["product_id"], str(product_id))
            self.assertEqual(body["sku"], sku)
            self.assertEqual((body["stock"], body["inventory_version"]), (3, 1))
            self.assertEqual(body["ledger_total"], 3)
            self.assertEqual([item["delta"] for item in body["movements"]], [5, -2])
            self.assertEqual(
                [item["operation_key"] for item in body["movements"]], operation_keys
            )
            self.assertEqual(
                [item["reason"] for item in body["movements"]],
                ["BE-021 opening stock", "BE-021 correction"],
            )
            self.assertEqual(draft.status_code, 200, draft.text)
            self.assertEqual(draft.json()["product_id"], str(draft_product_id))
            self.assertIsNone(draft.json()["stock"])
            self.assertIsNone(draft.json()["inventory_version"])
            self.assertEqual((draft.json()["ledger_total"], draft.json()["movements"]), (0, []))
            self.assertEqual(unknown.status_code, 404)
            self.assertEqual(unknown.json()["error"]["code"], "NOT_FOUND")
            self.assertEqual(guest.status_code, 401)
            self.assertEqual(guest.json()["error"]["code"], "UNAUTHENTICATED")
            self.assertEqual(buyer.status_code, 403)
            self.assertEqual(buyer.json()["error"]["code"], "FORBIDDEN")

            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                stock, version = db.execute(
                    "SELECT stock, version FROM inventory WHERE product_id = %s", (product_id,)
                ).fetchone()
                ledger_total = db.execute(
                    "SELECT COALESCE(sum(delta), 0) FROM stock_movements WHERE product_id = %s",
                    (product_id,),
                ).fetchone()[0]
                self.assertEqual((stock, version, ledger_total), (3, 1, 3))
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute("DELETE FROM stock_movements WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM inventory WHERE product_id = %s", (product_id,))
                db.execute(
                    "DELETE FROM products WHERE id = ANY(%s)",
                    ([product_id, draft_product_id],),
                )
                db.execute(
                    "DELETE FROM sessions WHERE id = ANY(%s)",
                    ([admin_session_id, buyer_session_id],),
                )
                db.execute("DELETE FROM users WHERE id = ANY(%s)", ([admin_id, buyer_id],))
                if category_created:
                    db.execute("DELETE FROM categories WHERE id = %s", (category_id,))
        self.assertNotIn(admin_email, log.getvalue())
        self.assertNotIn(buyer_email, log.getvalue())

    def test_be022_requires_reason_and_writes_idempotent_inventory_adjustment_on_postgres(self):
        suffix = uuid4().hex[:12]
        sku = f"BE022-STOCK-{suffix}"
        draft_sku = f"BE022-DRAFT-{suffix}"
        admin_email = f"be022-admin-{suffix}@example.com"
        buyer_email = f"be022-buyer-{suffix}@example.com"
        admin_session_id, buyer_session_id = uuid4(), uuid4()
        opening_key = f"BE022-OPEN-{suffix}"
        adjustment_key = f"BE022-ADJUST-{suffix}"
        log = StringIO()

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            category_row = db.execute(
                "INSERT INTO categories (code) VALUES ('laptop') "
                "ON CONFLICT (code) DO NOTHING RETURNING id"
            ).fetchone()
            category_created = category_row is not None
            category_id = (
                category_row[0]
                if category_row is not None
                else db.execute("SELECT id FROM categories WHERE code = 'laptop'").fetchone()[0]
            )
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            buyer_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'buyer') RETURNING id",
                (buyer_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour'), "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id, buyer_session_id, buyer_id),
            )
            product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE022 inventory fixture', 15000000, false, "
                "'BE-022 test fixture', true) RETURNING id",
                (category_id, sku),
            ).fetchone()[0]
            draft_product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE022 draft fixture', 0, false, "
                "'BE-022 test fixture', true) RETURNING id",
                (category_id, draft_sku),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO inventory (product_id, stock, version) VALUES (%s, 4, 1)",
                (product_id,),
            )
            db.execute(
                "INSERT INTO stock_movements "
                "(product_id, delta, movement_type, reason, operation_key) "
                "VALUES (%s, 4, 'opening', 'BE-022 opening balance', %s)",
                (product_id, opening_key),
            )

        async def exercise():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    path = f"/api/v1/admin/inventory/{sku}/adjustments"
                    admin = {"cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"}
                    buyer = {"cookie": f"{SESSION_COOKIE_NAME}={buyer_session_id}"}
                    missing_reason = await client.post(
                        path,
                        json={"delta": 3, "expected_version": 1},
                        headers={**admin, "Idempotency-Key": adjustment_key},
                    )
                    blank_reason = await client.post(
                        path,
                        json={"delta": 3, "reason": "  ", "expected_version": 1},
                        headers={**admin, "Idempotency-Key": adjustment_key},
                    )
                    missing_key = await client.post(
                        path,
                        json={"delta": 3, "reason": "restock", "expected_version": 1},
                        headers=admin,
                    )
                    payload = {
                        "delta": 3,
                        "reason": "BE-022 restock with reason",
                        "expected_version": 1,
                    }
                    created = await client.post(
                        path,
                        json=payload,
                        headers={**admin, "Idempotency-Key": adjustment_key},
                    )
                    replayed = await client.post(
                        path,
                        json=payload,
                        headers={**admin, "Idempotency-Key": adjustment_key},
                    )
                    reused = await client.post(
                        path,
                        json={**payload, "delta": 2},
                        headers={**admin, "Idempotency-Key": adjustment_key},
                    )
                    stale = await client.post(
                        path,
                        json={**payload, "expected_version": 1},
                        headers={**admin, "Idempotency-Key": f"BE022-STALE-{suffix}"},
                    )
                    overdraw = await client.post(
                        path,
                        json={"delta": -8, "reason": "must not overdraw", "expected_version": 2},
                        headers={**admin, "Idempotency-Key": f"BE022-OVERDRAW-{suffix}"},
                    )
                    unknown = await client.post(
                        f"/api/v1/admin/inventory/BE022-MISSING-{suffix}/adjustments",
                        json=payload,
                        headers={**admin, "Idempotency-Key": f"BE022-UNKNOWN-{suffix}"},
                    )
                    uninitialized = await client.post(
                        f"/api/v1/admin/inventory/{draft_sku}/adjustments",
                        json=payload,
                        headers={**admin, "Idempotency-Key": f"BE022-DRAFT-{suffix}"},
                    )
                    guest = await client.post(
                        path,
                        json=payload,
                        headers={"Idempotency-Key": f"BE022-GUEST-{suffix}"},
                    )
                    buyer_denied = await client.post(
                        path,
                        json=payload,
                        headers={**buyer, "Idempotency-Key": f"BE022-BUYER-{suffix}"},
                    )
                    cross_origin = await client.post(
                        path,
                        json=payload,
                        headers={
                            **admin,
                            "Idempotency-Key": f"BE022-ORIGIN-{suffix}",
                            "Origin": "https://attacker.example",
                        },
                    )
            return (
                missing_reason,
                blank_reason,
                missing_key,
                created,
                replayed,
                reused,
                stale,
                overdraw,
                unknown,
                uninitialized,
                guest,
                buyer_denied,
                cross_origin,
            )

        try:
            (
                missing_reason,
                blank_reason,
                missing_key,
                created,
                replayed,
                reused,
                stale,
                overdraw,
                unknown,
                uninitialized,
                guest,
                buyer_denied,
                cross_origin,
            ) = asyncio.run(exercise())
            for response in (missing_reason, blank_reason, missing_key):
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
            self.assertEqual(created.status_code, 201, created.text)
            self.assertEqual(created.headers["cache-control"], "no-store")
            self.assertEqual(
                (created.json()["stock"], created.json()["inventory_version"]), (7, 2)
            )
            self.assertEqual(created.json()["movement"]["reason"], "BE-022 restock with reason")
            self.assertEqual(created.json()["movement"]["delta"], 3)
            self.assertEqual(created.json()["movement"]["operation_key"], adjustment_key)
            self.assertEqual(replayed.status_code, 201, replayed.text)
            self.assertEqual(replayed.json(), created.json())
            self.assertEqual(reused.status_code, 409)
            self.assertEqual(reused.json()["error"]["code"], "IDEMPOTENCY_CONFLICT")
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(stale.json()["error"]["code"], "VERSION_CONFLICT")
            self.assertEqual(overdraw.status_code, 409)
            self.assertEqual(overdraw.json()["error"]["code"], "STOCK_CONFLICT")
            self.assertEqual(unknown.status_code, 404)
            self.assertEqual(unknown.json()["error"]["code"], "NOT_FOUND")
            self.assertEqual(uninitialized.status_code, 409)
            self.assertEqual(
                uninitialized.json()["error"]["code"], "INVENTORY_NOT_INITIALIZED"
            )
            self.assertEqual(guest.status_code, 401)
            self.assertEqual(guest.json()["error"]["code"], "UNAUTHENTICATED")
            self.assertEqual(buyer_denied.status_code, 403)
            self.assertEqual(buyer_denied.json()["error"]["code"], "FORBIDDEN")
            self.assertEqual(cross_origin.status_code, 403)
            self.assertEqual(cross_origin.json()["error"]["code"], "CSRF_VALIDATION_FAILED")

            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                stock, version = db.execute(
                    "SELECT stock, version FROM inventory WHERE product_id = %s", (product_id,)
                ).fetchone()
                ledger_total = db.execute(
                    "SELECT COALESCE(sum(delta), 0) FROM stock_movements WHERE product_id = %s",
                    (product_id,),
                ).fetchone()[0]
                movements = db.execute(
                    "SELECT operation_key, delta, reason FROM stock_movements "
                    "WHERE product_id = %s ORDER BY created_at, id",
                    (product_id,),
                ).fetchall()
                self.assertEqual((stock, version, ledger_total), (7, 2, 7))
                self.assertEqual(
                    movements,
                    [
                        (opening_key, 4, "BE-022 opening balance"),
                        (adjustment_key, 3, "BE-022 restock with reason"),
                    ],
                )
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute("DELETE FROM stock_movements WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM inventory WHERE product_id = %s", (product_id,))
                db.execute(
                    "DELETE FROM products WHERE id = ANY(%s)",
                    ([product_id, draft_product_id],),
                )
                db.execute(
                    "DELETE FROM sessions WHERE id = ANY(%s)",
                    ([admin_session_id, buyer_session_id],),
                )
                db.execute("DELETE FROM users WHERE id = ANY(%s)", ([admin_id, buyer_id],))
                if category_created:
                    db.execute("DELETE FROM categories WHERE id = %s", (category_id,))
        self.assertNotIn(admin_email, log.getvalue())
        self.assertNotIn(buyer_email, log.getvalue())

    def test_be023_rolls_back_balance_when_deferred_ledger_write_fails_on_postgres(self):
        suffix = uuid4().hex[:12]
        sku = f"BE023-ATOMIC-{suffix}"
        admin_email = f"be023-admin-{suffix}@example.com"
        admin_session_id = uuid4()
        operation_key = f"BE023-FAIL-{suffix}"
        function_name = f"be023_fail_ledger_{suffix}"
        trigger_name = f"be023_fail_ledger_{suffix}"
        failure_message = "BE023 injected deferred ledger failure"
        log = StringIO()

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            category_row = db.execute(
                "INSERT INTO categories (code) VALUES ('laptop') "
                "ON CONFLICT (code) DO NOTHING RETURNING id"
            ).fetchone()
            category_created = category_row is not None
            category_id = (
                category_row[0]
                if category_row is not None
                else db.execute("SELECT id FROM categories WHERE code = 'laptop'").fetchone()[0]
            )
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id),
            )
            product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE023 atomic fixture', 15000000, false, "
                "'BE-023 test fixture', true) RETURNING id",
                (category_id, sku),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO inventory (product_id, stock, version) VALUES (%s, 4, 1)",
                (product_id,),
            )
            db.execute(
                "INSERT INTO stock_movements "
                "(product_id, delta, movement_type, reason, operation_key) "
                "VALUES (%s, 4, 'opening', 'BE-023 opening balance', %s)",
                (product_id, f"BE023-OPEN-{suffix}"),
            )
            db.execute(
                f"CREATE FUNCTION {function_name}() RETURNS trigger LANGUAGE plpgsql AS "
                f"$$ BEGIN IF NEW.operation_key = '{operation_key}' THEN "
                f"RAISE EXCEPTION '{failure_message}'; END IF; RETURN NEW; END; $$"
            )
            db.execute(
                f"CREATE CONSTRAINT TRIGGER {trigger_name} AFTER INSERT ON stock_movements "
                f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
                f"EXECUTE FUNCTION {function_name}()"
            )

        async def adjust():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={
                        "origin": "http://testserver",
                        "cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}",
                        "Idempotency-Key": operation_key,
                    },
                ) as client:
                    return await client.post(
                        f"/api/v1/admin/inventory/{sku}/adjustments",
                        json={
                            "delta": 3,
                            "reason": "BE-023 failure injection",
                            "expected_version": 1,
                        },
                    )

        try:
            failed = asyncio.run(adjust())
            self.assertEqual(failed.status_code, 500, failed.text)
            self.assertEqual(failed.json()["error"]["code"], "INTERNAL_ERROR")
            self.assertEqual(
                failed.json()["error"]["request_id"], failed.headers["x-request-id"]
            )
            self.assertNotIn(failure_message, failed.text + log.getvalue())
            self.assertEqual(failed.headers["cache-control"], "no-store")

            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                self.assertEqual(
                    db.execute(
                        "SELECT stock, version FROM inventory WHERE product_id = %s",
                        (product_id,),
                    ).fetchone(),
                    (4, 1),
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM stock_movements "
                        "WHERE product_id = %s AND operation_key = %s",
                        (product_id, operation_key),
                    ).fetchone()[0],
                    0,
                )

            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute(f"DROP TRIGGER {trigger_name} ON stock_movements")
                db.execute(f"DROP FUNCTION {function_name}()")

            retried = asyncio.run(adjust())
            self.assertEqual(retried.status_code, 201, retried.text)
            self.assertEqual(
                (retried.json()["stock"], retried.json()["inventory_version"]), (7, 2)
            )
            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                stock, version = db.execute(
                    "SELECT stock, version FROM inventory WHERE product_id = %s", (product_id,)
                ).fetchone()
                ledger_total = db.execute(
                    "SELECT COALESCE(sum(delta), 0) FROM stock_movements WHERE product_id = %s",
                    (product_id,),
                ).fetchone()[0]
                self.assertEqual((stock, version, ledger_total), (7, 2, 7))
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM stock_movements "
                        "WHERE product_id = %s AND operation_key = %s",
                        (product_id, operation_key),
                    ).fetchone()[0],
                    1,
                )
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute(f"DROP TRIGGER IF EXISTS {trigger_name} ON stock_movements")
                db.execute(f"DROP FUNCTION IF EXISTS {function_name}()")
                db.execute("DELETE FROM stock_movements WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM inventory WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM products WHERE id = %s", (product_id,))
                db.execute("DELETE FROM sessions WHERE id = %s", (admin_session_id,))
                db.execute("DELETE FROM users WHERE id = %s", (admin_id,))
                if category_created:
                    db.execute("DELETE FROM categories WHERE id = %s", (category_id,))
        self.assertNotIn(admin_email, log.getvalue())

    def test_be024_concurrent_final_decrements_do_not_make_stock_negative_on_postgres(self):
        suffix = uuid4().hex[:12]
        sku = f"BE024-FINAL-{suffix}"
        admin_email = f"be024-admin-{suffix}@example.com"
        admin_session_id = uuid4()
        opening_key = f"BE024-OPEN-{suffix}"
        adjustment_keys = [f"BE024-DOWN-A-{suffix}", f"BE024-DOWN-B-{suffix}"]
        log = StringIO()

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            category_row = db.execute(
                "INSERT INTO categories (code) VALUES ('laptop') "
                "ON CONFLICT (code) DO NOTHING RETURNING id"
            ).fetchone()
            category_created = category_row is not None
            category_id = (
                category_row[0]
                if category_row is not None
                else db.execute("SELECT id FROM categories WHERE code = 'laptop'").fetchone()[0]
            )
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id),
            )
            product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE024 final stock fixture', 15000000, false, "
                "'BE-024 test fixture', true) RETURNING id",
                (category_id, sku),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO inventory (product_id, stock, version) VALUES (%s, 5, 1)",
                (product_id,),
            )
            db.execute(
                "INSERT INTO stock_movements "
                "(product_id, delta, movement_type, reason, operation_key) "
                "VALUES (%s, 5, 'opening', 'BE-024 opening balance', %s)",
                (product_id, opening_key),
            )

        async def concurrent_decrements():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={
                        "origin": "http://testserver",
                        "cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}",
                    },
                ) as client:
                    path = f"/api/v1/admin/inventory/{sku}/adjustments"
                    requests = [
                        client.post(
                            path,
                            json={
                                "delta": -4,
                                "reason": f"BE-024 competing decrement {index}",
                                "expected_version": 1,
                            },
                            headers={"Idempotency-Key": key},
                        )
                        for index, key in enumerate(adjustment_keys, start=1)
                    ]
                    return await asyncio.gather(*requests)

        try:
            first, second = asyncio.run(concurrent_decrements())
            responses = (first, second)
            self.assertEqual(sorted(response.status_code for response in responses), [201, 409])
            winner = next(response for response in responses if response.status_code == 201)
            loser = next(response for response in responses if response.status_code == 409)
            self.assertEqual(loser.json()["error"]["code"], "VERSION_CONFLICT")
            self.assertEqual((winner.json()["stock"], winner.json()["inventory_version"]), (1, 2))
            winner_key = winner.json()["movement"]["operation_key"]
            self.assertIn(winner_key, adjustment_keys)

            async def read_inventory():
                with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                    api = create_app(logger=create_access_logger(log))
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=api),
                        base_url="http://testserver",
                        headers={
                            "cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}",
                        },
                    ) as client:
                        return await client.get(f"/api/v1/admin/inventory/{sku}")

            detail = asyncio.run(read_inventory())
            self.assertEqual(detail.status_code, 200, detail.text)
            self.assertEqual(
                (detail.json()["stock"], detail.json()["inventory_version"]), (1, 2)
            )
            self.assertEqual(detail.json()["ledger_total"], 1)
            self.assertEqual([item["delta"] for item in detail.json()["movements"]], [5, -4])

            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                stock, version = db.execute(
                    "SELECT stock, version FROM inventory WHERE product_id = %s", (product_id,)
                ).fetchone()
                ledger_total = db.execute(
                    "SELECT COALESCE(sum(delta), 0) FROM stock_movements WHERE product_id = %s",
                    (product_id,),
                ).fetchone()[0]
                keys = db.execute(
                    "SELECT operation_key FROM stock_movements WHERE product_id = %s",
                    (product_id,),
                ).fetchall()
                self.assertEqual((stock, version, ledger_total), (1, 2, 1))
                self.assertEqual({row[0] for row in keys}, {opening_key, winner_key})
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute("DELETE FROM stock_movements WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM inventory WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM products WHERE id = %s", (product_id,))
                db.execute("DELETE FROM sessions WHERE id = %s", (admin_session_id,))
                db.execute("DELETE FROM users WHERE id = %s", (admin_id,))
                if category_created:
                    db.execute("DELETE FROM categories WHERE id = %s", (category_id,))
        self.assertNotIn(admin_email, log.getvalue())

    def test_be025_adjustment_actor_and_timestamp_come_from_server_on_postgres(self):
        suffix = uuid4().hex[:12]
        sku = f"BE025-ACTOR-{suffix}"
        admin_email = f"be025-admin-{suffix}@example.com"
        buyer_email = f"be025-buyer-{suffix}@example.com"
        admin_session_id, buyer_session_id = uuid4(), uuid4()
        opening_key = f"BE025-OPEN-{suffix}"
        adjustment_key = f"BE025-ADJUST-{suffix}"
        log = StringIO()

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
            category_row = db.execute(
                "INSERT INTO categories (code) VALUES ('laptop') "
                "ON CONFLICT (code) DO NOTHING RETURNING id"
            ).fetchone()
            category_created = category_row is not None
            category_id = (
                category_row[0]
                if category_row is not None
                else db.execute("SELECT id FROM categories WHERE code = 'laptop'").fetchone()[0]
            )
            admin_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'admin') RETURNING id",
                (admin_email,),
            ).fetchone()[0]
            buyer_id = db.execute(
                "INSERT INTO users (email, role) VALUES (%s, 'buyer') RETURNING id",
                (buyer_email,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO sessions (id, user_id, expires_at) VALUES "
                "(%s, %s, statement_timestamp() + interval '1 hour'), "
                "(%s, %s, statement_timestamp() + interval '1 hour')",
                (admin_session_id, admin_id, buyer_session_id, buyer_id),
            )
            product_id = db.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, 'BE025 actor fixture', 15000000, false, "
                "'BE-025 test fixture', true) RETURNING id",
                (category_id, sku),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO inventory (product_id, stock, version) VALUES (%s, 4, 1)",
                (product_id,),
            )
            db.execute(
                "INSERT INTO stock_movements "
                "(product_id, delta, movement_type, reason, operation_key) "
                "VALUES (%s, 4, 'opening', 'BE-025 opening balance', %s)",
                (product_id, opening_key),
            )

        async def exercise():
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                api = create_app(logger=create_access_logger(log))
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api),
                    base_url="http://testserver",
                    headers={"origin": "http://testserver"},
                ) as client:
                    path = f"/api/v1/admin/inventory/{sku}"
                    admin = {"cookie": f"{SESSION_COOKIE_NAME}={admin_session_id}"}
                    forged = await client.post(
                        f"{path}/adjustments",
                        json={
                            "delta": 3,
                            "reason": "BE-025 valid restock",
                            "expected_version": 1,
                            "actor_user_id": str(buyer_id),
                        },
                        headers={**admin, "Idempotency-Key": adjustment_key},
                    )
                    accepted = await client.post(
                        f"{path}/adjustments",
                        json={
                            "delta": 3,
                            "reason": "BE-025 valid restock",
                            "expected_version": 1,
                        },
                        headers={**admin, "Idempotency-Key": adjustment_key},
                    )
                    replayed = await client.post(
                        f"{path}/adjustments",
                        json={
                            "delta": 3,
                            "reason": "BE-025 valid restock",
                            "expected_version": 1,
                        },
                        headers={**admin, "Idempotency-Key": adjustment_key},
                    )
                    history = await client.get(path, headers=admin)
            return forged, accepted, replayed, history

        try:
            forged, accepted, replayed, history = asyncio.run(exercise())
            self.assertEqual(forged.status_code, 422, forged.text)
            self.assertEqual(forged.json()["error"]["code"], "VALIDATION_ERROR")
            self.assertEqual(accepted.status_code, 201, accepted.text)
            body = accepted.json()
            movement = body["movement"]
            self.assertEqual((body["stock"], body["inventory_version"]), (7, 2))
            self.assertEqual(movement["actor_user_id"], str(admin_id))
            self.assertEqual(movement["delta"], 3)
            created_at = datetime.fromisoformat(movement["created_at"])
            self.assertIsNotNone(created_at.tzinfo)
            self.assertIsNotNone(created_at.utcoffset())
            self.assertLessEqual(created_at, datetime.now(timezone.utc))
            self.assertEqual(replayed.status_code, 201, replayed.text)
            self.assertEqual(replayed.json(), body)

            self.assertEqual(history.status_code, 200, history.text)
            detail = history.json()
            self.assertEqual((detail["stock"], detail["inventory_version"]), (7, 2))
            self.assertEqual(detail["ledger_total"], 7)
            self.assertEqual(
                [(item["operation_key"], item["actor_user_id"]) for item in detail["movements"]],
                [(opening_key, None), (adjustment_key, str(admin_id))],
            )
            self.assertTrue(all(item["created_at"] for item in detail["movements"]))

            with psycopg.connect(self.env["DATABASE_URL_TEST"]) as db:
                stock, version = db.execute(
                    "SELECT stock, version FROM inventory WHERE product_id = %s", (product_id,)
                ).fetchone()
                ledger_total, movement_count = db.execute(
                    "SELECT COALESCE(sum(delta), 0), count(*) FROM stock_movements "
                    "WHERE product_id = %s",
                    (product_id,),
                ).fetchone()
                actor, db_created_at = db.execute(
                    "SELECT actor_user_id, created_at FROM stock_movements "
                    "WHERE operation_key = %s",
                    (adjustment_key,),
                ).fetchone()
            self.assertEqual((stock, version, ledger_total, movement_count), (7, 2, 7, 2))
            self.assertEqual(actor, admin_id)
            self.assertEqual(db_created_at, created_at)
        finally:
            with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True) as db:
                db.execute("DELETE FROM stock_movements WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM inventory WHERE product_id = %s", (product_id,))
                db.execute("DELETE FROM products WHERE id = %s", (product_id,))
                db.execute(
                    "DELETE FROM sessions WHERE id = ANY(%s)",
                    ([admin_session_id, buyer_session_id],),
                )
                db.execute("DELETE FROM users WHERE id = ANY(%s)", ([admin_id, buyer_id],))
                if category_created:
                    db.execute("DELETE FROM categories WHERE id = %s", (category_id,))
        self.assertNotIn(admin_email, log.getvalue())
        self.assertNotIn(buyer_email, log.getvalue())

    def test_db001_reset_is_scoped_and_restores_permissions(self):
        ids = "SELECT string_agg(oid::text, ',' ORDER BY datname) FROM pg_database WHERE datname IN ('review_dev','review_test')"
        before = self.sql("DEV", ids).split(",")
        for bad in ("review_dev", "postgres", "template1", "unknown_db", "a" * 64):
            self.script("reset-test-database", expected=1, DATABASE_TEST=bad)
        self.script("reset-test-database", expected=1, POSTGRES_DB="review_test", DATABASE_TEST="review_dev")
        self.script("reset-test-database", expected=1, POSTGRES_MIGRATION_PASSWORD="wrong")
        self.assertEqual(before, self.sql("DEV", ids).split(","))
        self.script("reset-test-database")
        after = self.sql("DEV", ids).split(",")
        self.assertEqual(before[0], after[0])
        self.assertNotEqual(before[1], after[1])
        self.assertIn("mismatch", self.script("verify-databases", expected=1))
        self.migrate("TEST", command.upgrade, "head")
        self.script("verify-databases")
        self.script("verify-migrations", HEAD)

    def test_db002_scram_and_existing_tables(self):
        for key in ("POSTGRES_APP_USER", "POSTGRES_MIGRATION_USER"):
            self.assertIn("postgres role", self.script("verify-roles", expected=1, **{key: "postgres"}))
        self.script("20-configure-roles")
        self.script("20-configure-roles")
        self.sql("TEST", "CREATE TABLE db002_privilege_probe AS SELECT 42 AS sentinel")
        try:
            for key in ("POSTGRES_APP_PASSWORD", "POSTGRES_MIGRATION_PASSWORD"):
                self.assertIn("password authentication failed",
                              self.script("verify-roles", expected=1, **{key: "wrong"}))
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(self.script, ["verify-roles", "verify-roles"]))
            for result in results:
                self.assertEqual(result.count("PASS"), 2)
            self.assertEqual(self.sql("TEST", "SELECT sentinel FROM db002_privilege_probe"), 42)
            self.assertEqual(self.sql("DEV", "SELECT count(*) FROM pg_tables WHERE tablename LIKE 'db002_%'"), 0)
        finally:
            self.sql("TEST", "DROP TABLE db002_privilege_probe")

    def test_db003_repeat_upgrade_and_target_guards(self):
        def check_heads():
            return subprocess.run(
                [sys.executable, "-B", "-m", "alembic", "-c", ALEMBIC_INI,
                 "-x", "target=test", "current", "--check-heads"],
                cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=30,
            )

        with self.assertRaises(RuntimeError):
            self.migrate("invalid", command.upgrade, "head")
        wrong = self.env["DATABASE_MIGRATION_URL_DEV"]
        for url in ("", wrong, self.env["DATABASE_MIGRATION_URL_TEST"] + "?dbname=review_dev",
                    self.env["DATABASE_MIGRATION_URL_TEST"].replace("intentshop_migrator", "intentshop_app")):
            with self.assertRaises(RuntimeError):
                self.migrate("TEST", command.upgrade, "head", DATABASE_MIGRATION_URL_TEST=url)
        self.migrate("TEST", command.downgrade, "base")
        self.assertEqual(self.sql("TEST", "SELECT count(*) FROM alembic_version"), 0)
        self.assertNotEqual(check_heads().returncode, 0)
        self.migrate("TEST", command.upgrade, "head")
        current = check_heads()
        self.assertEqual(current.returncode, 0)
        self.assertIn(HEAD, current.stdout)
        self.assertEqual(self.script("verify-migrations").count("PASS"), 2)
        for target in ("DEV", "TEST"):
            tables = "SELECT array_agg(oid ORDER BY oid) FROM pg_class WHERE relkind='r' AND relnamespace='public'::regnamespace"
            original = self.sql(target, tables)
            self.migrate(target, command.upgrade, "head")
            self.assertEqual(original, self.sql(target, tables))
            self.migrate(target, command.check)
        self.sql("TEST", "GRANT TRUNCATE ON alembic_version TO intentshop_app")
        try:
            self.migrate("TEST", command.current)
            self.assertIn("privileges", self.script("verify-migrations", HEAD, expected=1))
        finally:
            self.sql("TEST", "REVOKE TRUNCATE ON alembic_version FROM intentshop_app")
        self.script("verify-migrations", HEAD)
        self.script("verify-migrations", "wrong_head", expected=1)

    def test_be002_request_session_uses_app_role_and_rolls_back_on_failure(self):
        probe = "be002_session_probe"
        with psycopg.connect(
            self.env["DATABASE_MIGRATION_URL_TEST"], connect_timeout=5, autocommit=True
        ) as migration_connection:
            migration_connection.execute(
                f"CREATE TABLE public.{probe} (value text PRIMARY KEY)"
            )

        try:
            with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                failed_request = get_db()
                first_session = next(failed_request)
                identity = first_session.execute(
                    text("SELECT current_database(), current_user")
                ).one()
                self.assertEqual(
                    tuple(identity),
                    (self.env["POSTGRES_DB_TEST"], self.env["POSTGRES_APP_USER"]),
                )
                first_session.execute(
                    text(f"INSERT INTO public.{probe} (value) VALUES (:value)"),
                    {"value": "rollback-check"},
                )
                with self.assertRaisesRegex(RuntimeError, "forced rollback"):
                    failed_request.throw(RuntimeError("forced rollback"))

                next_request = get_db()
                second_session = next(next_request)
                self.assertIsNot(first_session, second_session)
                self.assertEqual(
                    second_session.execute(
                        text(f"SELECT value FROM public.{probe}")
                    ).scalars().all(),
                    [],
                )
                next_request.close()

                write_request = get_db()
                third_session = next(write_request)
                with third_session.begin():
                    third_session.execute(
                        text(f"INSERT INTO public.{probe} (value) VALUES (:value)"),
                        {"value": "committed-check"},
                    )
                write_request.close()

                read_request = get_db()
                fourth_session = next(read_request)
                self.assertIsNot(first_session, second_session)
                self.assertIsNot(second_session, third_session)
                self.assertIsNot(third_session, fourth_session)
                self.assertEqual(
                    fourth_session.execute(
                        text(f"SELECT value FROM public.{probe} ORDER BY value")
                    ).scalars().all(),
                    ["committed-check"],
                )
                read_request.close()
        finally:
            with psycopg.connect(
                self.env["DATABASE_MIGRATION_URL_TEST"], connect_timeout=5, autocommit=True
            ) as migration_connection:
                migration_connection.execute(f"DROP TABLE public.{probe}")

    def test_be002_parallel_http_transactions_are_isolated(self):
        output = StringIO()
        api = create_app(logger=create_access_logger(output))
        barrier = Barrier(2, timeout=10)
        pids = {}

        @api.post("/api/v1/_probe/{action}")
        def write(action: str, session: Annotated[Session, Depends(get_db)]):
            pids[action] = session.scalar(text("SELECT pg_backend_pid()"))
            session.execute(text("INSERT INTO be002_parallel VALUES (:action)"), {"action": action})
            barrier.wait()
            if action == "failed":
                raise RuntimeError("PRIVATE-TRANSACTION")
            session.commit()
            return {"committed": True}

        async def concurrent_requests():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api), base_url="http://testserver"
            ) as client:
                return await asyncio.gather(
                    client.post("/api/v1/_probe/failed"), client.post("/api/v1/_probe/saved")
                )

        with psycopg.connect(self.env["DATABASE_MIGRATION_URL_TEST"], autocommit=True,
                             connect_timeout=5) as migration:
            migration.execute("CREATE TABLE be002_parallel (value text PRIMARY KEY)")
            try:
                with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
                    failed, saved = asyncio.run(concurrent_requests())
                self.assertEqual((failed.status_code, saved.status_code), (500, 200))
                self.assertNotEqual(pids["failed"], pids["saved"])
                self.assertEqual(self.sql("TEST", "SELECT array_agg(value) FROM be002_parallel"), ["saved"])
                self.assertIsNone(self.sql("DEV", "SELECT to_regclass('public.be002_parallel')"))
                self.assertEqual(failed.json()["error"]["code"], "INTERNAL_ERROR")
                self.assertNotIn("PRIVATE-TRANSACTION", failed.text + output.getvalue())
                logs = [json.loads(line) for line in output.getvalue().splitlines()]
                self.assertEqual(len(logs), 2)
                self.assertEqual({r["route"] for r in logs}, {"/api/v1/_probe/{action}"})
                self.assertEqual({r["request_id"]: r["status_code"] for r in logs}, {
                    failed.headers["x-request-id"]: 500, saved.headers["x-request-id"]: 200,
                })
            finally:
                migration.execute("DROP TABLE be002_parallel")

    def test_be003_readiness_tracks_database_availability(self):
        async def health_responses():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                live = await client.get("/api/v1/health/live")
                ready = await client.get("/api/v1/health/ready")
                return (
                    live.status_code,
                    live.json(),
                    ready.status_code,
                    ready.json(),
                    ready.headers.get("x-request-id"),
                )

        available_settings = {**self.env, "INTENTSHOP_DB_TARGET": "test"}
        with patch.dict(os.environ, available_settings):
            available = asyncio.run(health_responses())
        self.assertEqual(
            available[:4], (200, {"status": "ok"}, 200, {"status": "ok"})
        )

        bad_url = make_url(self.env["DATABASE_URL_TEST"]).set(password="PRIVATE-wrong")
        with patch.dict(os.environ, {
            **available_settings, "DATABASE_URL_TEST": bad_url.render_as_string(hide_password=False)
        }):
            rejected = asyncio.run(health_responses())
        self.assertEqual(rejected[:3], (200, {"status": "ok"}, 503))
        self.assertEqual(rejected[3]["error"]["code"], "DATABASE_UNAVAILABLE")
        self.assertEqual(rejected[3]["error"]["request_id"], rejected[4])
        self.assertNotIn("PRIVATE-wrong", str(rejected))

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            closed_port = listener.getsockname()[1]
        unavailable_settings = {
            **self.env,
            "INTENTSHOP_DB_TARGET": "test",
            "POSTGRES_PORT": str(closed_port),
        }
        unavailable_settings["DATABASE_URL_TEST"] = make_url(
            self.env["DATABASE_URL_TEST"]
        ).set(port=closed_port).render_as_string(hide_password=False)
        with patch.dict(os.environ, unavailable_settings):
            unavailable = asyncio.run(health_responses())
        self.assertEqual(unavailable[0:2], (200, {"status": "ok"}))
        self.assertEqual(unavailable[2], 503)
        self.assertEqual(set(unavailable[3]), {"error"})
        error = unavailable[3]["error"]
        self.assertEqual(error["code"], "DATABASE_UNAVAILABLE")
        self.assertEqual(error["message"], "Database is not ready.")
        self.assertTrue(error["retryable"])
        self.assertEqual(error["request_id"], unavailable[4])
        self.assertRegex(error["request_id"], r"^[0-9a-f]{32}$")
        self.assertNotIn("Traceback", str(unavailable[3]))
        with patch.dict(os.environ, available_settings):
            recovered = asyncio.run(health_responses())
        self.assertEqual(recovered[:4], available[:4])
        self.assertEqual(len({available[4], rejected[4], unavailable[4], recovered[4]}), 4)
        dispose_database_engines()
        self.assertEqual(self.sql("TEST", """
            SELECT count(*) FROM pg_stat_activity
            WHERE datname = current_database() AND usename = 'intentshop_app'
        """), 0)

    def test_t01_stop_and_restart_same_database(self):
        """Keep one running API, target, and pool throughout an actual service outage."""
        async def cycle():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
                headers={"origin": "http://testserver"},
            ) as client:
                async def observe(expected_status):
                    ready = await client.get("/api/v1/health/ready")
                    live = await client.get("/api/v1/health/live")
                    self.assertEqual((live.status_code, live.json()), (200, {"status": "ok"}))
                    self.assertEqual(ready.status_code, expected_status)
                    if expected_status == 503:
                        error = ready.json()["error"]
                        self.assertEqual(error["code"], "DATABASE_UNAVAILABLE")
                        self.assertEqual(error["request_id"], ready.headers["x-request-id"])
                        self.assertRegex(error["request_id"], r"^[0-9a-f]{32}$")
                    else:
                        self.assertEqual(ready.json(), {"status": "ok"})

                await observe(200)
                credentials = {"email": f"outage-{uuid4().hex}@example.com", "password": "test-only"}
                created = await client.post("/api/v1/auth/register", json=credentials)
                self.assertEqual(created.status_code, 201)
                signed_in = await client.post("/api/v1/auth/login", json=credentials)
                self.assertEqual(signed_in.status_code, 200)
                session_id = client.cookies[SESSION_COOKIE_NAME]
                try:
                    self.compose("stop", "postgres")
                    await observe(503)
                    for failed in await asyncio.gather(
                        client.get("/api/v1/me"),
                        client.get("/api/v1/admin/access-check"),
                        client.post("/api/v1/auth/logout"),
                        client.post("/api/v1/auth/login", json=credentials),
                        client.post("/api/v1/auth/register", json=credentials),
                    ):
                        self.assertEqual(failed.status_code, 503)
                        error = failed.json()["error"]
                        self.assertEqual(error["code"], "DEPENDENCY_UNAVAILABLE")
                        self.assertTrue(error["retryable"])
                        self.assertEqual(error["request_id"], failed.headers["x-request-id"])
                        self.assertNotIn("set-cookie", failed.headers)
                        self.assertNotIn(session_id, failed.text)
                finally:
                    self.compose("start", "--wait", "--wait-timeout", "60", "postgres")
                self.assertEqual(self.compose("port", "postgres", "5432").strip(), f"127.0.0.1:{self.port}")
                await observe(200)
                self.assertEqual(client.cookies[SESSION_COOKIE_NAME], session_id)
                self.assertEqual((await client.get("/api/v1/me")).json()["id"], created.json()["id"])
                self.assertEqual((await client.get("/api/v1/admin/access-check")).status_code, 403)
                self.assertEqual((await client.post("/api/v1/auth/logout")).status_code, 204)
                self.assertEqual((await client.get("/api/v1/me")).status_code, 401)

        with patch.dict(os.environ, {**self.env, "INTENTSHOP_DB_TARGET": "test"}):
            try:
                asyncio.run(cycle())
            finally:
                dispose_database_engines()

    def test_db004_vector_preflight(self):
        error = self.script("verify-vector-support", expected=1, POSTGRES_APP_PASSWORD="wrong")
        self.assertIn("password authentication failed", error)
        self.assertNotIn("BLOCKED", error)
        output = self.script("verify-vector-support", expected=2)
        self.assertEqual(output.count("BLOCKED"), 2)
        if not self.vector:
            self.assertEqual(output.count("files are unavailable"), 2)
            return
        self.assertEqual(output.count("not enabled"), 2)
        for target in ("DEV", "TEST"):
            self.sql(target, "CREATE EXTENSION vector")
        self.assertEqual(self.script("verify-vector-support").count("PASS"), 2)
        self.sql("TEST", "REVOKE EXECUTE ON FUNCTION l2_distance(vector,vector) FROM PUBLIC")
        output = self.script("verify-vector-support", expected=2)
        self.assertIn("PASS · review_dev", output)
        self.assertIn("BLOCKED · review_test", output)
        self.assertIn("distance operator", output)

    def test_db005_restore_and_failure_cleanup(self):
        self.sql("TEST", "DROP TABLE IF EXISTS db005_backup_probe")
        self.addCleanup(self.sql, "TEST", "DROP TABLE IF EXISTS db005_backup_probe")
        self.sql("TEST", "CREATE TABLE db005_backup_probe (id integer PRIMARY KEY, note text)")
        self.sql("TEST", "INSERT INTO db005_backup_probe VALUES (2,NULL),(1,'Sao lưu'),(3,'Sao lưu')")
        query = "SELECT json_agg(t ORDER BY id) FROM db005_backup_probe t"
        original = self.sql("TEST", query)
        self.assertIn("rows match", self.script("backup-restore-test"))
        self.assertEqual(self.sql("TEST", query), original)
        # Corrupt only this rehearsal's archive after the list check, before restore.
        fail = """pg_restore() {
          command pg_restore "$@" || return $?
          if [[ $1 == --list ]]; then : > "$2"; fi
        }
        source /opt/intentshop-scripts/backup-restore-test.sh"""
        self.assertIn("pg_restore:", self.compose("exec", "-T", "postgres", "bash", "-c", fail, expected=1))
        self.assertEqual(self.sql("TEST", query), original)
        self.assertEqual(self.sql("DEV", "SELECT count(*) FROM pg_database WHERE datname LIKE 'db005_restore_%'"), 0)
        self.assertEqual(self.compose("exec", "-T", "postgres", "find", "/tmp", "-name", "intentshop-db005.*"), "")

    def test_db006_users_normalize_email_and_preserve_account_state(self):
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration = self.env["DATABASE_MIGRATION_URL_" + target]
                token = uuid4().hex[:12]
                email = f"Case.{token}@example.invalid"
                duplicate = f"case.{token}@example.invalid"

                with psycopg.connect(url, autocommit=True) as app:
                    self.assertEqual(
                        app.execute("SELECT current_user").fetchone()[0], self.env["POSTGRES_APP_USER"]
                    )
                    users_before = app.execute("SELECT count(*) FROM users").fetchone()[0]
                    sessions_before = app.execute("SELECT count(*) FROM sessions").fetchone()[0]
                    created = app.execute(
                        "INSERT INTO users (email) VALUES (%s) "
                        "RETURNING id, email, email_normalized, created_at, role, password_hash",
                        (email,),
                    ).fetchone()
                    self.assertIsNotNone(created[0])
                    self.assertEqual(created[1:3], (email, email.lower()))
                    self.assertIsNotNone(created[3])
                    self.assertEqual(created[4], "buyer")
                    self.assertIsNone(created[5])
                    with self.assertRaises(psycopg.errors.UniqueViolation):
                        app.execute("INSERT INTO users (email) VALUES (%s)", (duplicate,))
                    changed = f"Renamed.{token}@example.invalid"
                    normalized = app.execute(
                        "UPDATE users SET email = %s WHERE id = %s RETURNING email_normalized",
                        (changed, created[0]),
                    ).fetchone()[0]
                    self.assertEqual(normalized, changed.lower())
                    self.assertEqual(app.execute("SELECT count(*) FROM users").fetchone()[0], users_before + 1)
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        app.execute("CREATE TABLE public.db006_forbidden (id integer)")

                self.migrate(target, command.upgrade, "head")
                with psycopg.connect(url, autocommit=True) as app:
                    self.assertEqual(app.execute("SELECT count(*) FROM users").fetchone()[0], users_before + 1)
                    self.assertEqual(app.execute("SELECT count(*) FROM sessions").fetchone()[0], sessions_before)
                with psycopg.connect(migration, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'users'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    columns = owner.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'users' "
                        "ORDER BY ordinal_position"
                    ).fetchall()
                    self.assertEqual(
                        [row[0] for row in columns],
                        ["id", "email", "email_normalized", "created_at", "role", "password_hash"],
                    )

    def test_db006_concurrent_email_variants_have_one_owner(self):
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                email = f"race.{uuid4().hex}@example.invalid"
                start = Barrier(2, timeout=10)

                def create(address):
                    with psycopg.connect(url, autocommit=True, connect_timeout=5) as conn:
                        start.wait()
                        try:
                            conn.execute("INSERT INTO users (email) VALUES (%s)", (address,))
                        except psycopg.errors.UniqueViolation as error:
                            return error.diag.constraint_name
                        return "created"

                with ThreadPoolExecutor(2) as pool:
                    results = list(pool.map(create, (email, email.upper())))
                self.assertCountEqual(results, ["created", "uq_users_email_normalized"])
                with psycopg.connect(url) as conn:
                    self.assertEqual(conn.execute(
                        "SELECT count(*) FROM users WHERE email_normalized = %s", (email,)
                    ).fetchone()[0], 1)

    def test_db007_roles_are_constrained_and_existing_users_default_to_buyer(self):
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                self.migrate(target, command.downgrade, "db006_users")
                token = uuid4().hex[:12]
                legacy_email = f"legacy.{token}@example.invalid"
                default_email = f"newbuyer.{token}@example.invalid"
                admin_email = f"newadmin.{token}@example.invalid"
                invalid_email = f"invalid.{token}@example.invalid"

                with psycopg.connect(url, autocommit=True) as app:
                    app.execute("INSERT INTO users (email) VALUES (%s)", (legacy_email,))
                    users_before = app.execute("SELECT count(*) FROM users").fetchone()[0]
                    self.assertIsNone(
                        app.execute("SELECT to_regclass('public.sessions')").fetchone()[0]
                    )

                self.migrate(target, command.upgrade, "head")
                with psycopg.connect(url, autocommit=True) as app:
                    self.assertEqual(app.execute("SELECT count(*) FROM users").fetchone()[0], users_before)
                    self.assertEqual(
                        app.execute("SELECT role FROM users WHERE email = %s", (legacy_email,)).fetchone()[0],
                        "buyer",
                    )
                    default_role = app.execute(
                        "INSERT INTO users (email) VALUES (%s) RETURNING role", (default_email,)
                    ).fetchone()[0]
                    admin_role = app.execute(
                        "INSERT INTO users (email, role) VALUES (%s, %s) RETURNING role",
                        (admin_email, "admin"),
                    ).fetchone()[0]
                    self.assertEqual((default_role, admin_role), ("buyer", "admin"))
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app.execute(
                            "INSERT INTO users (email, role) VALUES (%s, %s)",
                            (invalid_email, "seller"),
                        )
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app.execute("UPDATE users SET role = 'Admin' WHERE email = %s", (default_email,))
                    with self.assertRaises(psycopg.errors.NotNullViolation):
                        app.execute("UPDATE users SET role = NULL WHERE email = %s", (default_email,))
                    self.assertEqual(app.execute(
                        "SELECT role FROM users WHERE email = %s", (default_email,)
                    ).fetchone()[0], "buyer")
                    self.assertEqual(
                        app.execute("SELECT count(*) FROM users").fetchone()[0], users_before + 2
                    )
                    roles = app.execute("SELECT DISTINCT role FROM users ORDER BY role").fetchall()
                    self.assertEqual([row[0] for row in roles], ["admin", "buyer"])
                    self.assertEqual(app.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)

                self.migrate(target, command.upgrade, "head")
                self.migrate(target, command.check)
                with psycopg.connect(url, autocommit=True) as app:
                    self.assertEqual(
                        app.execute("SELECT count(*) FROM users").fetchone()[0], users_before + 2
                    )

    def test_db008_sessions_require_a_user_and_expire_without_changing_users(self):
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration = self.env["DATABASE_MIGRATION_URL_" + target]
                self.migrate(target, command.downgrade, "db007_user_roles")
                token = uuid4().hex[:12]
                email = f"session.{token}@example.invalid"

                with psycopg.connect(url, autocommit=True) as app:
                    self.assertIsNone(
                        app.execute("SELECT to_regclass('public.sessions')").fetchone()[0]
                    )
                    user_id = app.execute(
                        "INSERT INTO users (email) VALUES (%s) RETURNING id", (email,)
                    ).fetchone()[0]
                    users_before = app.execute("SELECT count(*) FROM users").fetchone()[0]

                self.migrate(target, command.upgrade, "head")
                with psycopg.connect(url, autocommit=True) as app:
                    self.assertEqual(app.execute("SELECT count(*) FROM users").fetchone()[0], users_before)
                    self.assertEqual(app.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)
                    valid = app.execute(
                        "INSERT INTO sessions (user_id, expires_at) VALUES (%s, now() + interval '1 day') "
                        "RETURNING id, created_at",
                        (user_id,),
                    ).fetchone()
                    self.assertIsNotNone(valid[0])
                    self.assertIsNotNone(valid[1])
                    app.execute(
                        "INSERT INTO sessions (user_id, expires_at) VALUES (%s, now() - interval '1 second')",
                        (user_id,),
                    )
                    with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                        app.execute(
                            "INSERT INTO sessions (user_id, expires_at) VALUES (%s, now() + interval '1 day')",
                            (uuid4(),),
                        )
                    with self.assertRaises(psycopg.errors.NotNullViolation):
                        app.execute("INSERT INTO sessions (user_id) VALUES (%s)", (user_id,))
                    with self.assertRaises(psycopg.errors.NotNullViolation):
                        app.execute("INSERT INTO sessions (expires_at) VALUES (statement_timestamp())")
                    with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                        app.execute("DELETE FROM users WHERE id = %s", (user_id,))
                    self.assertEqual(app.execute("SELECT count(*) FROM sessions").fetchone()[0], 2)
                    self.assertEqual(
                        app.execute(
                            "SELECT count(*) FROM sessions "
                            "WHERE expires_at > statement_timestamp() AND revoked_at IS NULL"
                        ).fetchone()[0],
                        1,
                    )
                    self.assertEqual(app.execute("SELECT count(*) FROM users").fetchone()[0], users_before)

                self.migrate(target, command.upgrade, "head")
                self.migrate(target, command.check)
                with psycopg.connect(url, autocommit=True) as app:
                    self.assertEqual(app.execute("SELECT count(*) FROM sessions").fetchone()[0], 2)
                    self.assertEqual(
                        app.execute(
                            "SELECT count(*) FROM sessions "
                            "WHERE expires_at > statement_timestamp() AND revoked_at IS NULL"
                        ).fetchone()[0],
                        1,
                    )
                    self.assertEqual(app.execute("SELECT count(*) FROM users").fetchone()[0], users_before)
                with psycopg.connect(migration, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'sessions'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )

    def test_db009_active_lookup_checks_owner_revocation_and_statement_time(self):
        for target in ("dev", "test"):
            with self.subTest(target=target), patch.dict(
                os.environ, {**self.env, "INTENTSHOP_DB_TARGET": target}
            ), get_session_factory()() as db:
                db.execute(text("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'"))
                a, b = (User(email=f"{uuid4().hex}@example.invalid") for _ in range(2))
                db.add_all([a, b])
                db.flush()
                boundary = db.scalar(text("SELECT statement_timestamp()"))
                future = boundary + timedelta(days=1)
                # The transaction began before this boundary. now() would still count it.
                self.assertLess(db.scalar(text("SELECT now()")), boundary)
                first = UserSession(user_id=a.id, expires_at=future)
                second = UserSession(user_id=a.id, expires_at=future)
                other = UserSession(user_id=b.id, expires_at=future)
                expired = UserSession(user_id=a.id, expires_at=boundary)
                db.add_all([first, second, other, expired])
                db.flush()

                def active_ids(user):
                    return {row.id for row in db.scalars(UserSession.active_for(user.id))}

                self.assertEqual(active_ids(a), {first.id, second.id})
                first.revoked_at = db.scalar(text("SELECT statement_timestamp()"))
                db.flush()
                self.assertEqual(active_ids(a), {second.id})
                self.assertEqual(active_ids(b), {other.id})

    def test_db009_revocation_removes_active_sessions_and_index_is_valid(self):
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration = self.env["DATABASE_MIGRATION_URL_" + target]
                self.migrate(target, command.downgrade, "db008_sessions")
                token = uuid4().hex[:12]
                email = f"revocation.{token}@example.invalid"

                with psycopg.connect(url, autocommit=True) as app:
                    user_id = app.execute(
                        "INSERT INTO users (email) VALUES (%s) RETURNING id", (email,)
                    ).fetchone()[0]
                    app.execute(
                        "INSERT INTO sessions (user_id, expires_at) VALUES (%s, now() + interval '1 day')",
                        (user_id,),
                    )
                    session_id = app.execute(
                        "INSERT INTO sessions (user_id, expires_at) VALUES (%s, now() + interval '2 days') RETURNING id",
                        (user_id,),
                    ).fetchone()[0]
                    users_before = app.execute("SELECT count(*) FROM users").fetchone()[0]
                    sessions_before = app.execute("SELECT count(*) FROM sessions").fetchone()[0]
                    active_before = app.execute(
                        "SELECT count(*) FROM sessions "
                        "WHERE expires_at > statement_timestamp()"
                    ).fetchone()[0]

                self.migrate(target, command.upgrade, "head")
                with psycopg.connect(url, autocommit=True) as app:
                    self.assertEqual(app.execute("SELECT count(*) FROM users").fetchone()[0], users_before)
                    self.assertEqual(
                        app.execute("SELECT count(*) FROM sessions").fetchone()[0], sessions_before
                    )
                    self.assertEqual(
                        app.execute(
                            "SELECT count(*) FROM sessions "
                            "WHERE expires_at > statement_timestamp() AND revoked_at IS NULL"
                        ).fetchone()[0],
                        active_before,
                    )
                    self.assertEqual(
                        app.execute("SELECT count(*) FROM sessions WHERE revoked_at IS NULL").fetchone()[0],
                        sessions_before,
                    )
                    revoked_at = app.execute(
                        "UPDATE sessions SET revoked_at = now() "
                        "WHERE id = %s AND revoked_at IS NULL RETURNING revoked_at",
                        (session_id,),
                    ).fetchone()[0]
                    self.assertIsNotNone(revoked_at)
                    self.assertEqual(
                        app.execute(
                            "SELECT count(*) FROM sessions "
                            "WHERE expires_at > statement_timestamp() AND revoked_at IS NULL"
                        ).fetchone()[0],
                        active_before - 1,
                    )
                    self.assertIsNone(
                        app.execute(
                            "UPDATE sessions SET revoked_at = now() "
                            "WHERE id = %s AND revoked_at IS NULL RETURNING revoked_at",
                            (session_id,),
                        ).fetchone()
                    )

                self.migrate(target, command.upgrade, "head")
                self.migrate(target, command.check)
                with psycopg.connect(url, autocommit=True) as app:
                    self.assertEqual(app.execute("SELECT count(*) FROM users").fetchone()[0], users_before)
                    self.assertEqual(
                        app.execute("SELECT count(*) FROM sessions").fetchone()[0], sessions_before
                    )
                    self.assertEqual(
                        app.execute(
                            "SELECT count(*) FROM sessions "
                            "WHERE expires_at > statement_timestamp() AND revoked_at IS NULL"
                        ).fetchone()[0],
                        active_before - 1,
                    )
                with psycopg.connect(migration, autocommit=True) as owner:
                    indexdef = owner.execute(
                        "SELECT indexdef FROM pg_indexes "
                        "WHERE schemaname = 'public' AND tablename = 'sessions' "
                        "AND indexname = 'ix_sessions_active_user_expiry'"
                    ).fetchone()[0]
                    self.assertIn("(user_id, expires_at)", indexdef)
                    self.assertIn("WHERE (revoked_at IS NULL)", indexdef)
                    self.assertEqual(
                        owner.execute(
                            "SELECT indisvalid FROM pg_index "
                            "WHERE indexrelid = 'public.ix_sessions_active_user_expiry'::regclass"
                        ).fetchone()[0],
                        True,
                    )

    def test_db010_identity_seed_guards_both_targets(self):
        def counts():
            return [self.sql(target, "SELECT count(*) FROM users") for target in ("DEV", "TEST")]

        before = counts()
        for args in ((), ("prod",), ("dev", "test")):
            self.script("seed-identities", *args, expected=2)
        for target in ("dev", "test"):
            with self.subTest(target=target):
                refused = self.script(
                    "seed-identities", target, expected=1,
                    POSTGRES_DB="review_test", DATABASE_TEST="review_dev",
                )
                self.assertIn("does not match the initialized dev/test pair", refused)
                failed = self.script("seed-identities", target, expected=1, POSTGRES_APP_PASSWORD="wrong")
                self.assertIn("password authentication failed", failed)
                self.assertNotIn("PASS", failed)
        self.assertEqual(counts(), before)

    def test_db010_identity_seed_is_idempotent_and_preserves_roles_and_sessions(self):
        expected_roles = {
            "admin@intentshop.invalid": "admin",
            "buyer-a@intentshop.invalid": "buyer",
            "buyer-b@intentshop.invalid": "buyer",
        }

        def snapshot(conn):
            users = conn.execute(
                "SELECT email_normalized, role, id, email, created_at FROM users ORDER BY id"
            ).fetchall()
            sessions = conn.execute(
                "SELECT id, user_id, created_at, expires_at, revoked_at, "
                "expires_at > statement_timestamp() AND revoked_at IS NULL FROM sessions ORDER BY id"
            ).fetchall()
            return users, sessions

        for target, other in (("DEV", "TEST"), ("TEST", "DEV")):
            with self.subTest(target=target), psycopg.connect(
                self.env["DATABASE_URL_" + target], autocommit=True
            ) as app, psycopg.connect(self.env["DATABASE_URL_" + other], autocommit=True) as peer:
                peer_before = snapshot(peer)
                users_before, sessions_before = snapshot(app)
                existing_roles = {row[0]: row[1] for row in users_before if row[0] in expected_roles}
                self.assertEqual(
                    existing_roles,
                    {email: expected_roles[email] for email in existing_roles},
                )
                # Check conflicts at the first and last insert, including a case variant.
                for address, conflicting_role in (("buyer-a@intentshop.invalid", "admin"),
                                                   ("Admin@IntentShop.invalid", "buyer")):
                    existing = app.execute(
                        "SELECT id, role FROM users WHERE email_normalized = %s", (address.lower(),)
                    ).fetchone()
                    if existing is None:
                        conflict = app.execute(
                            "INSERT INTO users (email, role) VALUES (%s, %s) RETURNING id",
                            (address, conflicting_role),
                        ).fetchone()[0]
                    else:
                        conflict = existing[0]
                        with psycopg.connect(
                            self.env["DATABASE_MIGRATION_URL_" + target], autocommit=True
                        ) as owner:
                            owner.execute(
                                "UPDATE users SET role = %s WHERE id = %s",
                                (conflicting_role, conflict),
                            )
                    try:
                        conflicted = snapshot(app)
                        failed = self.script("seed-identities", target.lower(), expected=1)
                        self.assertIn("role conflict or incomplete fixture", failed)
                        self.assertEqual(snapshot(app), conflicted)
                    finally:
                        if existing is None:
                            app.execute("DELETE FROM users WHERE id = %s", (conflict,))
                        else:
                            with psycopg.connect(
                                self.env["DATABASE_MIGRATION_URL_" + target], autocommit=True
                            ) as owner:
                                owner.execute(
                                    "UPDATE users SET role = %s WHERE id = %s", (existing[1], conflict)
                                )

                with ThreadPoolExecutor(2) as pool:
                    runs = [pool.submit(self.script, "seed-identities", target.lower()) for _ in range(2)]
                    for run in runs:
                        self.assertIn("three identity fixtures verified", run.result())

                users, sessions = snapshot(app)
                self.assertEqual(sessions, sessions_before)
                missing_before = set(expected_roles) - set(existing_roles)
                self.assertEqual(len(users), len(users_before) + len(missing_before))
                self.assertTrue(set(users_before).issubset(users))
                created = set(users) - set(users_before)
                self.assertEqual(
                    {row[0]: row[1] for row in created},
                    {email: expected_roles[email] for email in missing_before},
                )
                self.assertEqual(
                    {row[0]: row[1] for row in users if row[0] in expected_roles}, expected_roles
                )
                buyer_id = next(row[2] for row in users if row[0] == "buyer-a@intentshop.invalid")
                added = app.execute(
                    "INSERT INTO sessions (user_id, expires_at, revoked_at) VALUES "
                    "(%s, now() + interval '1 day', NULL), (%s, now(), NULL), "
                    "(%s, now() + interval '1 day', now()) RETURNING id",
                    (buyer_id, buyer_id, buyer_id),
                ).fetchall()
                new_ids = {row[0] for row in added}
                before_repeat = snapshot(app)
                self.assertEqual(len(new_ids), 3)
                self.assertEqual([row for row in before_repeat[1] if row[0] not in new_ids], sessions)
                self.assertCountEqual(
                    [row[-1] for row in before_repeat[1] if row[0] in new_ids and row[1] == buyer_id],
                    [True, False, False],
                )
                self.assertIn("three identity fixtures verified", self.script("seed-identities", target.lower()))
                self.assertEqual(snapshot(app), before_repeat)
                # Free the fixture name without deleting B or breaking existing session FKs.
                buyer_b = next(row for row in users if row[0] == "buyer-b@intentshop.invalid")
                app.execute(
                    "UPDATE users SET email = %s WHERE id = %s",
                    (f"db010-{uuid4().hex}@example.com", buyer_b[2]),
                )
                partial, _ = snapshot(app)
                try:
                    self.script("seed-identities", target.lower())
                    refilled, preserved_sessions = snapshot(app)
                    self.assertEqual(preserved_sessions, before_repeat[1])
                    self.assertEqual([row for row in refilled if row[0] != buyer_b[0]], partial)
                    self.assertEqual(
                        {row[0]: row[1] for row in refilled if row[0] in expected_roles}, expected_roles
                    )
                finally:
                    original_ids = {row[2] for row in partial}
                    for row in snapshot(app)[0]:
                        if row[0] == buyer_b[0] and row[2] not in original_ids:
                            app.execute("DELETE FROM users WHERE id = %s", (row[2],))
                    app.execute("UPDATE users SET email = %s WHERE id = %s", (buyer_b[3], buyer_b[2]))
                self.assertEqual(snapshot(app), before_repeat)
                self.assertEqual(snapshot(peer), peer_before)
                self.migrate(target, command.check)
        self.assertIn("rows match", self.script("backup-restore-test"))

    def test_db011_categories_require_unique_codes_and_preserve_accounts(self):
        products_in_head = revision_is_applied("db012_products")
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                suffix = uuid4().hex
                codes = (f"db011-laptop-{suffix}", f"db011-accessory-{suffix}")
                with psycopg.connect(url, autocommit=True) as app_connection:
                    self.assertEqual(
                        app_connection.execute("SELECT current_user").fetchone()[0],
                        self.env["POSTGRES_APP_USER"],
                    )
                    counts_before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions), "
                        "to_regclass('public.products') IS NOT NULL"
                    ).fetchone()
                    self.assertEqual(counts_before[3], products_in_head)
                    self.assertEqual(counts_before[0], 0)
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*) FROM pg_constraint "
                            "WHERE conrelid = 'public.sessions'::regclass AND contype = 'f'"
                        ).fetchone()[0],
                        1,
                    )
                    created = []
                    try:
                        for code in codes:
                            row = app_connection.execute(
                                "INSERT INTO categories (code) VALUES (%s) RETURNING id, code",
                                (code,),
                            ).fetchone()
                            self.assertIsInstance(row[0], UUID)
                            self.assertEqual(row[1], code)
                            created.append(row[0])
                        with self.assertRaises(psycopg.errors.UniqueViolation):
                            app_connection.execute(
                                "INSERT INTO categories (code) VALUES (%s)", (codes[0],)
                            )
                        with self.assertRaises(psycopg.errors.NotNullViolation):
                            app_connection.execute("INSERT INTO categories (code) VALUES (NULL)")
                        start_together = Barrier(2)

                        def insert_same_code():
                            with psycopg.connect(url, autocommit=True) as connection:
                                start_together.wait(timeout=10)
                                try:
                                    return connection.execute(
                                        "INSERT INTO categories (code) VALUES (%s) RETURNING id",
                                        (f"db011-race-{suffix}",),
                                    ).fetchone()[0]
                                except psycopg.errors.UniqueViolation:
                                    return None

                        with ThreadPoolExecutor(2) as pool:
                            concurrent_ids = list(pool.map(lambda _: insert_same_code(), range(2)))
                        self.assertEqual(sum(value is not None for value in concurrent_ids), 1)
                        created.extend(value for value in concurrent_ids if value is not None)
                        self.assertEqual(
                            app_connection.execute(
                                "SELECT code FROM categories WHERE id = ANY(%s) ORDER BY code",
                                (created,),
                            ).fetchall(),
                            [(codes[1],), (codes[0],), (f"db011-race-{suffix}",)],
                        )
                    finally:
                        if created:
                            app_connection.execute(
                                "DELETE FROM categories WHERE id = ANY(%s)", (created,)
                            )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions), "
                            "to_regclass('public.products') IS NOT NULL"
                        ).fetchone(),
                        counts_before,
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*) FROM pg_constraint "
                            "WHERE conrelid = 'public.sessions'::regclass AND contype = 'f'"
                        ).fetchone()[0],
                        1,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'categories'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    unique_constraint = owner.execute(
                        "SELECT contype FROM pg_constraint "
                        "WHERE conrelid = 'public.categories'::regclass "
                        "AND conname = 'uq_categories_code'"
                    ).fetchone()
                    self.assertEqual(unique_constraint, ("u",))

                model_constraint = next(
                    constraint
                    for constraint in Category.__table__.constraints
                    if constraint.name == "uq_categories_code"
                )
                self.assertEqual([column.name for column in model_constraint.columns], ["code"])

    def test_db012_products_require_category_and_unique_sku(self):
        self.assertTrue(revision_is_applied("db012_products"))
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                token = uuid4().hex
                with psycopg.connect(url, autocommit=True) as app_connection:
                    self.assertEqual(
                        app_connection.execute("SELECT current_user").fetchone()[0],
                        self.env["POSTGRES_APP_USER"],
                    )
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), (SELECT count(*) FROM users), "
                        "(SELECT count(*) FROM sessions)"
                    ).fetchone()
                    self.assertEqual(before[0:2], (0, 0))
                    categories = []
                    product_ids = []
                    try:
                        for code in (f"db012-laptop-{token}", f"db012-accessory-{token}"):
                            categories.append(
                                app_connection.execute(
                                    "INSERT INTO categories (code) VALUES (%s) RETURNING id",
                                    (code,),
                                ).fetchone()[0]
                            )
                        first = app_connection.execute(
                            "INSERT INTO products (category_id, sku, name) "
                            "VALUES (%s, %s, %s) RETURNING id",
                            (categories[0], f"DB012-{token}", "Original product"),
                        ).fetchone()[0]
                        product_ids.append(first)
                        with self.assertRaises(psycopg.errors.UniqueViolation):
                            app_connection.execute(
                                "INSERT INTO products (category_id, sku, name) VALUES (%s, %s, %s)",
                                (categories[1], f"DB012-{token}", "Replacement product"),
                            )
                        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                            app_connection.execute(
                                "INSERT INTO products (category_id, sku, name) "
                                "VALUES (%s, %s, %s)",
                                (uuid4(), f"DB012-unknown-{token}", "Unknown category"),
                            )
                        stored = app_connection.execute(
                            "SELECT category_id, sku, name FROM products WHERE id = %s", (first,)
                        ).fetchone()
                        self.assertEqual(
                            stored, (categories[0], f"DB012-{token}", "Original product")
                        )
                        start_together = Barrier(2)

                        def insert_same_sku():
                            with psycopg.connect(url, autocommit=True) as connection:
                                start_together.wait(timeout=10)
                                try:
                                    return connection.execute(
                                        "INSERT INTO products (category_id, sku, name) "
                                        "VALUES (%s, %s, %s) RETURNING id",
                                        (categories[0], f"DB012-race-{token}", "Concurrent item"),
                                    ).fetchone()[0]
                                except psycopg.errors.UniqueViolation:
                                    return None

                        with ThreadPoolExecutor(2) as pool:
                            concurrent_ids = list(pool.map(lambda _: insert_same_sku(), range(2)))
                        self.assertEqual(sum(value is not None for value in concurrent_ids), 1)
                        product_ids.extend(value for value in concurrent_ids if value is not None)
                        self.assertEqual(
                            app_connection.execute(
                                "SELECT count(*) FROM products WHERE sku IN (%s, %s)",
                                (f"DB012-{token}", f"DB012-race-{token}"),
                            ).fetchone()[0],
                            2,
                        )
                    finally:
                        if product_ids:
                            app_connection.execute(
                                "DELETE FROM products WHERE id = ANY(%s)", (product_ids,)
                            )
                        if categories:
                            app_connection.execute(
                                "DELETE FROM categories WHERE id = ANY(%s)", (categories,)
                            )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), (SELECT count(*) FROM users), "
                            "(SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'products'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    constraints = dict(
                        owner.execute(
                            "SELECT conname, contype FROM pg_constraint "
                            "WHERE conrelid = 'public.products'::regclass"
                        ).fetchall()
                    )
                    self.assertEqual(constraints["uq_products_sku"], "u")
                    self.assertEqual(constraints["fk_products_category_id_categories"], "f")

                constraints = {constraint.name: constraint for constraint in Product.__table__.constraints}
                self.assertEqual([column.name for column in constraints["uq_products_sku"].columns], ["sku"])
                self.assertEqual(
                    [column.name for column in constraints["fk_products_category_id_categories"].columns],
                    ["category_id"],
                )
                self.migrate(target, command.check)

    def test_db013_products_reject_negative_prices_and_block_zero_price_sales(self):
        self.assertTrue(revision_is_applied("db013_product_price_active"))
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                token = uuid4().hex
                with psycopg.connect(url, autocommit=True) as app_connection:
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), "
                        "(SELECT count(DISTINCT sku) FROM products), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                    ).fetchone()
                    self.assertEqual(before[:3], (0, 0, 0))
                    category_id = app_connection.execute(
                        "INSERT INTO categories (code) VALUES (%s) RETURNING id",
                        (f"db013-laptop-{token}",),
                    ).fetchone()[0]
                    product_ids = []
                    try:
                        draft = app_connection.execute(
                            "INSERT INTO products (category_id, sku, name) "
                            "VALUES (%s, %s, %s) RETURNING id, price_vnd, active",
                            (category_id, f"DB013-draft-{token}", "Unpriced draft"),
                        ).fetchone()
                        product_ids.append(draft[0])
                        self.assertEqual(draft[1:], (0, False))
                        active = app_connection.execute(
                            "INSERT INTO products (category_id, sku, name, price_vnd, active) "
                            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                            (category_id, f"DB013-active-{token}", "Priced product", 125000, True),
                        ).fetchone()[0]
                        product_ids.append(active)
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            app_connection.execute(
                                "INSERT INTO products "
                                "(category_id, sku, name, price_vnd, active) "
                                "VALUES (%s, %s, %s, -1, false)",
                                (category_id, f"DB013-negative-{token}", "Negative price"),
                            )
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            app_connection.execute(
                                "INSERT INTO products "
                                "(category_id, sku, name, price_vnd, active) "
                                "VALUES (%s, %s, %s, 0, true)",
                                (category_id, f"DB013-free-active-{token}", "Free listing"),
                            )
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            app_connection.execute(
                                "UPDATE products SET price_vnd = -1 WHERE id = %s", (active,)
                            )
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            app_connection.execute(
                                "UPDATE products SET price_vnd = 0 WHERE id = %s", (active,)
                            )
                        with self.assertRaises(psycopg.errors.NotNullViolation):
                            app_connection.execute(
                                "UPDATE products SET price_vnd = NULL WHERE id = %s", (active,)
                            )
                        with self.assertRaises(psycopg.errors.NotNullViolation):
                            app_connection.execute(
                                "UPDATE products SET active = NULL WHERE id = %s", (active,)
                            )
                        self.assertEqual(
                            app_connection.execute(
                                "SELECT price_vnd, active FROM products WHERE id = %s", (active,)
                            ).fetchone(),
                            (125000, True),
                        )
                        self.assertEqual(
                            app_connection.execute(
                                "SELECT count(*) FROM products "
                                "WHERE active AND price_vnd > 0"
                            ).fetchone()[0],
                            1,
                        )
                    finally:
                        if product_ids:
                            app_connection.execute(
                                "DELETE FROM products WHERE id = ANY(%s)", (product_ids,)
                            )
                        app_connection.execute(
                            "DELETE FROM categories WHERE id = %s", (category_id,)
                        )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(DISTINCT sku) FROM products), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                    data_types = dict(
                        app_connection.execute(
                            "SELECT column_name, data_type FROM information_schema.columns "
                            "WHERE table_schema = 'public' AND table_name = 'products' "
                            "AND column_name IN ('price_vnd', 'active')"
                        ).fetchall()
                    )
                    self.assertEqual(data_types, {"price_vnd": "bigint", "active": "boolean"})

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'products'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    checks = dict(
                        owner.execute(
                            "SELECT conname, contype FROM pg_constraint "
                            "WHERE conrelid = 'public.products'::regclass"
                        ).fetchall()
                    )
                    self.assertEqual(checks["ck_products_price_vnd_nonnegative"], "c")
                    self.assertEqual(checks["ck_products_active_requires_positive_price"], "c")

                model_constraints = {
                    constraint.name: constraint for constraint in Product.__table__.constraints
                }
                self.assertEqual(
                    " ".join(
                        str(model_constraints["ck_products_price_vnd_nonnegative"].sqltext)
                        .lower()
                        .split()
                    ),
                    "price_vnd >= 0",
                )
                self.assertEqual(
                    " ".join(
                        str(model_constraints["ck_products_active_requires_positive_price"].sqltext)
                        .lower()
                        .split()
                    ),
                    "not active or price_vnd > 0",
                )
                self.migrate(target, command.check)

    def test_db014_product_version_increments_once_and_rejects_stale_updates(self):
        self.assertTrue(revision_is_applied("db014_product_versioning"))
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                token = uuid4().hex
                with psycopg.connect(url, autocommit=True) as app_connection:
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), "
                        "(SELECT count(DISTINCT sku) FROM products), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                    ).fetchone()
                    self.assertEqual(before[:3], (0, 0, 0))
                    category_id = app_connection.execute(
                        "INSERT INTO categories (code) VALUES (%s) RETURNING id",
                        (f"db014-laptop-{token}",),
                    ).fetchone()[0]
                    product_id = app_connection.execute(
                        "INSERT INTO products (category_id, sku, name, price_vnd, active) "
                        "VALUES (%s, %s, %s, 125000, true) RETURNING id",
                        (category_id, f"DB014-{token}", "Versioned product"),
                    ).fetchone()[0]
                    try:
                        initial = app_connection.execute(
                            "SELECT version, updated_at FROM products WHERE id = %s",
                            (product_id,),
                        ).fetchone()
                        self.assertEqual(initial[0], 1)
                        self.assertIsNotNone(initial[1].tzinfo)
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            app_connection.execute(
                                "UPDATE products SET version = 0 WHERE id = %s", (product_id,)
                            )

                        with patch.dict(
                            os.environ,
                            {**self.env, "INTENTSHOP_DB_TARGET": target.lower()},
                        ), get_session_factory()() as db:
                            product = db.get(Product, product_id)
                            self.assertIsNotNone(product)
                            assert product is not None
                            self.assertEqual(product.version, 1)
                            initial_updated_at = product.updated_at
                            product.name = "Updated once"
                            db.commit()
                            db.refresh(product)
                            self.assertEqual(product.version, 2)
                            self.assertGreater(product.updated_at, initial_updated_at)
                            after_single_update = product.updated_at

                        with patch.dict(
                            os.environ,
                            {**self.env, "INTENTSHOP_DB_TARGET": target.lower()},
                        ):
                            factory = get_session_factory()
                            with factory() as winner, factory() as stale:
                                winning_product = winner.get(Product, product_id)
                                stale_product = stale.get(Product, product_id)
                                self.assertIsNotNone(winning_product)
                                self.assertIsNotNone(stale_product)
                                assert winning_product is not None and stale_product is not None
                                self.assertEqual(
                                    (winning_product.version, stale_product.version), (2, 2)
                                )
                                winning_product.price_vnd = 150000
                                winner.commit()
                                winner.refresh(winning_product)
                                self.assertEqual(winning_product.version, 3)
                                self.assertGreater(winning_product.updated_at, after_single_update)
                                stale_product.name = "Stale overwrite"
                                with self.assertRaises(StaleDataError):
                                    stale.commit()
                                stale.rollback()

                        final = app_connection.execute(
                            "SELECT name, price_vnd, version FROM products WHERE id = %s",
                            (product_id,),
                        ).fetchone()
                        self.assertEqual(final, ("Updated once", 150000, 3))
                        data_types = dict(
                            app_connection.execute(
                                "SELECT column_name, data_type "
                                "FROM information_schema.columns "
                                "WHERE table_schema = 'public' AND table_name = 'products' "
                                "AND column_name IN ('version', 'updated_at')"
                            ).fetchall()
                        )
                        self.assertEqual(
                            data_types,
                            {
                                "version": "integer",
                                "updated_at": "timestamp with time zone",
                            },
                        )
                    finally:
                        app_connection.execute(
                            "DELETE FROM products WHERE id = %s", (product_id,)
                        )
                        app_connection.execute(
                            "DELETE FROM categories WHERE id = %s", (category_id,)
                        )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(DISTINCT sku) FROM products), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'products'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    version_check = owner.execute(
                        "SELECT contype FROM pg_constraint "
                        "WHERE conrelid = 'public.products'::regclass "
                        "AND conname = 'ck_products_version_positive'"
                    ).fetchone()
                    self.assertEqual(version_check, ("c",))

                self.assertIs(Product.__mapper__.version_id_col, Product.__table__.c.version)
                self.migrate(target, command.check)

    def test_db015_seed_catalog_is_idempotent_and_keeps_synthetic_provenance(self):
        self.assertTrue(revision_is_applied("db015_product_provenance"))
        products = read_catalog()
        self.assertEqual(len(products), 12)
        with tempfile.TemporaryDirectory() as directory:
            invalid_catalog = Path(directory) / "catalog.csv"
            invalid_catalog.write_text(
                CATALOG_PATH.read_text(encoding="utf-8-sig").replace(
                    ",synthetic", ",unverified", 1
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                ValueError, r"Catalog row 2 \(SKU L01\): source must be labelled synthetic"
            ):
                read_catalog(invalid_catalog)

        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                with psycopg.connect(url, autocommit=True) as app_connection:
                    self.assertEqual(
                        app_connection.execute("SELECT current_user").fetchone()[0],
                        self.env["POSTGRES_APP_USER"],
                    )
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), "
                        "(SELECT count(DISTINCT sku) FROM products), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                    ).fetchone()
                    self.assertEqual(before[:3], (0, 0, 0))
                    constraints_before = dict(
                        app_connection.execute(
                            "SELECT conname, contype FROM pg_constraint "
                            "WHERE conrelid = 'public.products'::regclass "
                            "AND conname IN ('fk_products_category_id_categories', 'uq_products_sku')"
                        ).fetchall()
                    )
                    self.assertEqual(
                        constraints_before,
                        {
                            "fk_products_category_id_categories": "f",
                            "uq_products_sku": "u",
                        },
                    )
                    self.assertEqual(seed_catalog(app_connection), (3, 12))
                    self.assertEqual(seed_catalog(app_connection), (3, 12))
                    after_seed = app_connection.execute(
                        "SELECT count(*), count(DISTINCT sku), "
                        "count(*) FILTER (WHERE source = %s AND is_synthetic), "
                        "count(*) FILTER (WHERE NOT is_synthetic), "
                        "count(*) FILTER (WHERE categories.id IS NULL) "
                        "FROM products LEFT JOIN categories ON categories.id = products.category_id",
                        (SOURCE_PROVENANCE,),
                    ).fetchone()
                    self.assertEqual(after_seed, (12, 12, 12, 0, 0))
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(DISTINCT code) FROM categories"
                        ).fetchone()[0],
                        3,
                    )
                    sku = products[0].sku
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE products SET is_synthetic = false "
                            "WHERE sku = %s AND source = %s",
                            (sku, SOURCE_PROVENANCE),
                        )
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE products SET source = '   ' WHERE sku = %s", (sku,)
                        )
                    original_name = next(product.name for product in products if product.sku == sku)
                    app_connection.execute(
                        "UPDATE products SET name = 'conflicting manual edit' WHERE sku = %s",
                        (sku,),
                    )
                    with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                        seed_catalog(app_connection)
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT name, source, is_synthetic FROM products WHERE sku = %s",
                            (sku,),
                        ).fetchone(),
                        ("conflicting manual edit", SOURCE_PROVENANCE, True),
                    )
                    app_connection.execute(
                        "UPDATE products SET name = %s WHERE sku = %s", (original_name, sku)
                    )
                    constraints_after = dict(
                        app_connection.execute(
                            "SELECT conname, contype FROM pg_constraint "
                            "WHERE conrelid = 'public.products'::regclass "
                            "AND conname IN ('fk_products_category_id_categories', 'uq_products_sku')"
                        ).fetchall()
                    )
                    self.assertEqual(constraints_after, constraints_before)
                    app_connection.execute(
                        "DELETE FROM products WHERE sku = ANY(%s)",
                        ([product.sku for product in products],),
                    )
                    app_connection.execute(
                        "DELETE FROM categories WHERE code = ANY(%s)",
                        (sorted({product.category for product in products}),),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(DISTINCT sku) FROM products), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'products'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    provenance_checks = dict(
                        owner.execute(
                            "SELECT conname, contype FROM pg_constraint "
                            "WHERE conrelid = 'public.products'::regclass "
                            "AND conname IN ('ck_products_source_nonblank', "
                            "'ck_products_synthetic_source_label')"
                        ).fetchall()
                    )
                    self.assertEqual(
                        provenance_checks,
                        {
                            "ck_products_source_nonblank": "c",
                            "ck_products_synthetic_source_label": "c",
                        },
                    )
                self.migrate(target, command.check)

    def test_db016_laptop_specs_are_one_to_one_and_keep_catalog_skus(self):
        self.assertTrue(revision_is_applied("db016_laptop_specs"))
        products = read_catalog()
        laptops = sorted(
            (product for product in products if product.category == "laptop"),
            key=lambda product: product.sku,
        )
        self.assertEqual(len(laptops), 8)
        self.assertEqual(len(products), 12)
        self.assertEqual(
            list(LaptopSpec.__table__.primary_key.columns.keys()), ["product_id"]
        )
        foreign_keys = list(LaptopSpec.__table__.foreign_keys)
        self.assertEqual(len(foreign_keys), 1)
        self.assertEqual(foreign_keys[0].name, "fk_laptop_specs_product_id_products")
        self.assertEqual(foreign_keys[0].target_fullname, "products.id")

        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                with psycopg.connect(url, autocommit=True) as app_connection:
                    self.assertEqual(
                        app_connection.execute("SELECT current_user").fetchone()[0],
                        self.env["POSTGRES_APP_USER"],
                    )
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), "
                        "(SELECT count(DISTINCT sku) FROM products), "
                        "(SELECT count(*) FROM laptop_specs), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                    ).fetchone()
                    # Earlier database regressions leave auth fixtures behind;
                    # DB-016 must preserve that baseline while starting with an
                    # empty catalog and no laptop-spec rows.
                    self.assertEqual(before[:4], (0, 0, 0, 0))

                    constraints_before = dict(
                        app_connection.execute(
                            "SELECT conname, contype FROM pg_constraint "
                            "WHERE conrelid = 'public.laptop_specs'::regclass "
                            "AND conname IN ('pk_laptop_specs', "
                            "'fk_laptop_specs_product_id_products')"
                        ).fetchall()
                    )
                    self.assertEqual(
                        constraints_before,
                        {
                            "pk_laptop_specs": "p",
                            "fk_laptop_specs_product_id_products": "f",
                        },
                    )

                    # Compare every persisted SKU and its core fields against the
                    # checked source before attaching temporary spec rows.
                    self.assertEqual(seed_catalog(app_connection), (3, 12))
                    self.assertEqual(seed_catalog(app_connection), (3, 12))
                    stored = app_connection.execute(
                        "SELECT products.sku, categories.code, products.name, "
                        "products.price_vnd, products.active, products.source, "
                        "products.is_synthetic FROM products "
                        "JOIN categories ON categories.id = products.category_id "
                        "ORDER BY products.sku"
                    ).fetchall()
                    expected = sorted(
                        (
                            product.sku,
                            product.category,
                            product.name,
                            product.price_vnd,
                            product.active,
                            SOURCE_PROVENANCE,
                            True,
                        )
                        for product in products
                    )
                    self.assertEqual(stored, expected)

                    laptop_rows = app_connection.execute(
                        "SELECT products.id, products.sku FROM products "
                        "JOIN categories ON categories.id = products.category_id "
                        "WHERE categories.code = 'laptop' ORDER BY products.sku"
                    ).fetchall()
                    self.assertEqual([row[1] for row in laptop_rows], [p.sku for p in laptops])
                    first_id, first_sku = laptop_rows[0]
                    second_id, _ = laptop_rows[1]
                    app_connection.execute(
                        "INSERT INTO laptop_specs (product_id) VALUES (%s)", (first_id,)
                    )
                    app_connection.execute(
                        "INSERT INTO laptop_specs (product_id) VALUES (%s)", (second_id,)
                    )
                    with self.assertRaises(psycopg.errors.UniqueViolation):
                        app_connection.execute(
                            "INSERT INTO laptop_specs (product_id) VALUES (%s)", (first_id,)
                        )
                    with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                        app_connection.execute(
                            "INSERT INTO laptop_specs (product_id) VALUES (%s)", (uuid4(),)
                        )
                    for statement in (
                        "INSERT INTO laptop_specs(product_id) SELECT id FROM products WHERE sku='A01'",
                        "UPDATE products SET category_id=(SELECT id FROM categories WHERE code='mouse') "
                        "WHERE sku='L01'",
                        "UPDATE categories SET code='notebook' WHERE code='laptop'",
                        "UPDATE products SET requires_port='USB-C' WHERE sku='L01'",
                    ):
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            app_connection.execute(statement)
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*) FROM laptop_specs"
                        ).fetchone()[0],
                        2,
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*), count(DISTINCT sku) FROM products"
                        ).fetchone(),
                        (12, 12),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT products.sku FROM laptop_specs "
                            "JOIN products ON products.id = laptop_specs.product_id "
                            "ORDER BY products.sku"
                        ).fetchall(),
                        [(laptops[0].sku,), (laptops[1].sku,)],
                    )

                    app_connection.execute("DELETE FROM laptop_specs")
                    app_connection.execute(
                        "DELETE FROM products WHERE sku = ANY(%s)",
                        ([product.sku for product in products],),
                    )
                    app_connection.execute(
                        "DELETE FROM categories WHERE code = ANY(%s)",
                        (sorted({product.category for product in products}),),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(DISTINCT sku) FROM products), "
                            "(SELECT count(*) FROM laptop_specs), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'laptop_specs'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    self.assertEqual(
                        dict(
                            owner.execute(
                                "SELECT conname, contype FROM pg_constraint "
                                "WHERE conrelid = 'public.laptop_specs'::regclass "
                                "AND conname IN ('pk_laptop_specs', "
                                "'fk_laptop_specs_product_id_products')"
                            ).fetchall()
                        ),
                        constraints_before,
                    )
                self.migrate(target, command.check)

    def test_db017_laptop_spec_values_preserve_unknowns_and_catalog_source(self):
        self.assertTrue(revision_is_applied("db017_laptop_spec_values"))
        products = read_catalog()
        laptops = [product for product in products if product.category == "laptop"]
        self.assertEqual(len(laptops), 8)
        unknown_weight = next(product for product in laptops if product.sku == "L08")
        self.assertIsNone(unknown_weight.weight_g)
        self.assertEqual(
            (unknown_weight.ram_gb, unknown_weight.ssd_gb, unknown_weight.vram_gb),
            (16, 512, 0),
        )
        self.assertTrue(LaptopSpec.__table__.c.weight_g.nullable)
        self.assertTrue(LaptopSpec.__table__.c.ram_gb.nullable)
        expected_checks = {
            "ck_laptop_specs_ram_positive",
            "ck_laptop_specs_ssd_positive",
            "ck_laptop_specs_weight_positive_when_known",
            "ck_laptop_specs_vram_nonnegative",
            "ck_laptop_specs_gpu_type",
        }
        self.assertTrue(expected_checks.issubset({c.name for c in LaptopSpec.__table__.constraints}))

        with tempfile.TemporaryDirectory() as directory:
            invalid_catalog = Path(directory) / "catalog.csv"
            source = CATALOG_PATH.read_text(encoding="utf-8-sig")
            invalid_catalog.write_text(
                source.replace(
                    "L08,Tán Lá 14,laptop,17490000,4,1,16,512,,integrated,0",
                    "L08,Tán Lá 14,laptop,17490000,4,1,16,512,0,integrated,0",
                    1,
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                ValueError, r"Catalog row 9 \(SKU L08\): weight_g must be positive whole grams or blank"
            ):
                read_catalog(invalid_catalog)

        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                with psycopg.connect(url, autocommit=True) as app_connection:
                    self.assertEqual(
                        app_connection.execute("SELECT current_user").fetchone()[0],
                        self.env["POSTGRES_APP_USER"],
                    )
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), "
                        "(SELECT count(DISTINCT sku) FROM products), "
                        "(SELECT count(*) FROM laptop_specs), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                    ).fetchone()
                    self.assertEqual(before[:4], (0, 0, 0, 0))
                    self.assertEqual(seed_catalog(app_connection), (3, 12))
                    active_before_specs = app_connection.execute(
                        "SELECT sku, active FROM products ORDER BY sku"
                    ).fetchall()
                    self.assertEqual(seed_laptop_specs(app_connection), 8)
                    self.assertEqual(seed_laptop_specs(app_connection), 8)

                    stored_specs = app_connection.execute(
                        "SELECT products.sku, laptop_specs.ram_gb, laptop_specs.ssd_gb, "
                        "laptop_specs.gpu_type, laptop_specs.weight_g, laptop_specs.vram_gb "
                        "FROM laptop_specs JOIN products ON products.id = laptop_specs.product_id "
                        "ORDER BY products.sku"
                    ).fetchall()
                    expected_specs = sorted(
                        (
                            product.sku,
                            product.ram_gb,
                            product.ssd_gb,
                            product.gpu_type,
                            product.weight_g,
                            product.vram_gb,
                        )
                        for product in laptops
                    )
                    self.assertEqual(stored_specs, expected_specs)
                    self.assertEqual(len(stored_specs), 8)
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT weight_g FROM laptop_specs "
                            "JOIN products ON products.id = laptop_specs.product_id "
                            "WHERE products.sku = 'L08'"
                        ).fetchone(),
                        (None,),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT vram_gb FROM laptop_specs "
                            "JOIN products ON products.id = laptop_specs.product_id "
                            "WHERE products.sku = 'L08'"
                        ).fetchone(),
                        (0,),
                    )
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE laptop_specs SET weight_g = 0 "
                            "WHERE product_id = (SELECT id FROM products WHERE sku = 'L08')"
                        )
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE laptop_specs SET ram_gb = 0 "
                            "WHERE product_id = (SELECT id FROM products WHERE sku = 'L01')"
                        )
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE laptop_specs SET gpu_type = 'unknown' "
                            "WHERE product_id = (SELECT id FROM products WHERE sku = 'L01')"
                        )
                    for sku, vram in (("L01", 1), ("L02", 0), ("L02", -1)):
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            app_connection.execute(
                                "UPDATE laptop_specs SET vram_gb = %s "
                                "WHERE product_id = (SELECT id FROM products WHERE sku = %s)",
                                (vram, sku),
                            )
                    with app_connection.transaction(force_rollback=True):
                        self.assertEqual(
                            app_connection.execute(
                                "UPDATE laptop_specs SET vram_gb = NULL, ssd_gb = NULL "
                                "WHERE product_id = (SELECT id FROM products WHERE sku='L02') "
                                "RETURNING vram_gb, ssd_gb"
                            ).fetchone(),
                            (None, None),
                        )

                    app_connection.execute(
                        "UPDATE laptop_specs SET weight_g = 1499 "
                        "WHERE product_id = (SELECT id FROM products WHERE sku = 'L01')"
                    )
                    with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                        seed_laptop_specs(app_connection)
                    app_connection.execute(
                        "UPDATE laptop_specs SET weight_g = 1420 "
                        "WHERE product_id = (SELECT id FROM products WHERE sku = 'L01')"
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT sku, active FROM products ORDER BY sku"
                        ).fetchall(),
                        active_before_specs,
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*) FROM laptop_specs "
                            "JOIN products ON products.id = laptop_specs.product_id "
                            "JOIN categories ON categories.id = products.category_id "
                            "WHERE categories.code <> 'laptop'"
                        ).fetchone()[0],
                        0,
                    )

                    app_connection.execute("DELETE FROM laptop_specs")
                    app_connection.execute(
                        "DELETE FROM products WHERE sku = ANY(%s)",
                        ([product.sku for product in products],),
                    )
                    app_connection.execute(
                        "DELETE FROM categories WHERE code = ANY(%s)",
                        (sorted({product.category for product in products}),),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(DISTINCT sku) FROM products), "
                            "(SELECT count(*) FROM laptop_specs), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'laptop_specs'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    checks = dict(
                        owner.execute(
                            "SELECT conname, contype FROM pg_constraint "
                            "WHERE conrelid = 'public.laptop_specs'::regclass "
                            "AND conname IN ('pk_laptop_specs', "
                            "'fk_laptop_specs_product_id_products', "
                            "'ck_laptop_specs_ram_positive', 'ck_laptop_specs_ssd_positive', "
                            "'ck_laptop_specs_weight_positive_when_known', "
                            "'ck_laptop_specs_vram_nonnegative', 'ck_laptop_specs_gpu_type')"
                        ).fetchall()
                    )
                    self.assertEqual(
                        checks,
                        {
                            "pk_laptop_specs": "p",
                            "fk_laptop_specs_product_id_products": "f",
                            **{name: "c" for name in expected_checks},
                        },
                    )

                self.migrate(target, command.downgrade, "db016_laptop_specs")
                with psycopg.connect(url) as app_connection:
                    remaining_columns = app_connection.execute(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'laptop_specs' "
                        "AND column_name IN ('ram_gb', 'ssd_gb', 'gpu_type', 'weight_g', 'vram_gb')"
                    ).fetchone()[0]
                    self.assertEqual(remaining_columns, 0)
                self.migrate(target, command.upgrade, "head")
                self.migrate(target, command.check)

    def test_db018_ports_match_source_without_name_inference(self):
        self.assertTrue(revision_is_applied("db018_explicit_ports"))
        products = sorted(read_catalog(), key=lambda product: product.sku)
        laptops = [product for product in products if product.category == "laptop"]
        accessories = [product for product in products if product.category != "laptop"]
        self.assertEqual((len(laptops), len(accessories)), (8, 4))

        with tempfile.TemporaryDirectory() as directory:
            name_only = Path(directory) / "name-only.csv"
            name_only.write_text(
                CATALOG_PATH.read_text(encoding="utf-8-sig").replace(
                    "A01,Chuột Sỏi A,mouse,290000,4,1,,,,,,,USB-A,chuot,synthetic",
                    "A01,Chuột USB-C,mouse,290000,4,1,,,,,,,USB-A,chuot,synthetic",
                    1,
                ),
                encoding="utf-8",
            )
            renamed = next(product for product in read_catalog(name_only) if product.sku == "A01")
            self.assertEqual(renamed.name, "Chuột USB-C")
            self.assertEqual(renamed.requires_port, "USB-A")

            invalid_port = Path(directory) / "invalid-port.csv"
            invalid_port.write_text(
                CATALOG_PATH.read_text(encoding="utf-8-sig").replace(
                    "USB-A,chuot,synthetic", "USB-D,chuot,synthetic", 1
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                ValueError, r"Catalog row 10 \(SKU A01\): requires_port must be USB-A, USB-C or blank"
            ):
                read_catalog(invalid_port)

        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                with psycopg.connect(url, autocommit=True) as app_connection:
                    self.assertEqual(
                        app_connection.execute("SELECT current_user").fetchone()[0],
                        self.env["POSTGRES_APP_USER"],
                    )
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), "
                        "(SELECT count(DISTINCT sku) FROM products), "
                        "(SELECT count(*) FROM laptop_specs), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                    ).fetchone()
                    self.assertEqual(before[:4], (0, 0, 0, 0))
                    self.assertEqual(seed_catalog(app_connection), (3, 12))
                    self.assertEqual(seed_laptop_specs(app_connection), 8)
                    active_before_ports = app_connection.execute(
                        "SELECT sku, active FROM products ORDER BY sku"
                    ).fetchall()
                    self.assertEqual(seed_connectivity(app_connection), (8, 4))
                    first_versions = app_connection.execute(
                        "SELECT sku, version, updated_at FROM products ORDER BY sku"
                    ).fetchall()
                    self.assertEqual(
                        [(sku, version) for sku, version, _ in first_versions],
                        [(p.sku, 2 if p.requires_port else 1) for p in products],
                    )
                    self.assertEqual(seed_connectivity(app_connection), (8, 4))
                    self.assertEqual(app_connection.execute(
                        "SELECT sku, version, updated_at FROM products ORDER BY sku"
                    ).fetchall(), first_versions)

                    laptop_rows = app_connection.execute(
                        "SELECT products.sku, laptop_specs.ports FROM laptop_specs "
                        "JOIN products ON products.id = laptop_specs.product_id "
                        "JOIN categories ON categories.id = products.category_id "
                        "WHERE categories.code = 'laptop' ORDER BY products.sku"
                    ).fetchall()
                    self.assertEqual(
                        laptop_rows,
                        [
                            (product.sku, list(product.ports) if product.ports is not None else None)
                            for product in laptops
                        ],
                    )
                    accessory_rows = app_connection.execute(
                        "SELECT products.sku, products.requires_port FROM products "
                        "JOIN categories ON categories.id = products.category_id "
                        "WHERE categories.code <> 'laptop' ORDER BY products.sku"
                    ).fetchall()
                    self.assertEqual(
                        accessory_rows,
                        [(product.sku, product.requires_port) for product in accessories],
                    )
                    port_by_laptop = {
                        sku: set(ports) for sku, ports in laptop_rows if ports is not None
                    }
                    usb_c_laptops = sorted(
                        sku for sku, ports in port_by_laptop.items() if "USB-C" in ports
                    )
                    self.assertEqual(usb_c_laptops, ["L01", "L02", "L03", "L04", "L06"])
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT requires_port FROM products WHERE sku = 'L01'"
                        ).fetchone(),
                        (None,),
                    )
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE products SET requires_port = 'USB-D' WHERE sku = 'A01'"
                        )
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE laptop_specs SET ports = '{\"USB-A\": true}'::json "
                            "WHERE product_id = (SELECT id FROM products WHERE sku = 'L01')"
                        )
                    l01_id = app_connection.execute(
                        "SELECT id FROM products WHERE sku='L01'"
                    ).fetchone()[0]
                    for bad_ports in (["USB-D"], ["USB-A", "USB-A"], [None], [1], [["USB-C"]]):
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            app_connection.execute(
                                "UPDATE laptop_specs SET ports = %s::json WHERE product_id = %s",
                                (json.dumps(bad_ports), l01_id),
                            )
                    with patch.dict(
                        os.environ, {**self.env, "INTENTSHOP_DB_TARGET": target.lower()}
                    ), get_session_factory().begin() as db:
                        laptop = db.get(LaptopSpec, l01_id)
                        laptop.ports = None
                        db.flush()
                        self.assertTrue(db.scalar(text(
                            "SELECT ports IS NULL FROM laptop_specs WHERE product_id = :id"
                        ), {"id": l01_id}))
                        laptop.ports = ["USB-C", "USB-A"]
                    self.assertEqual(seed_connectivity(app_connection), (8, 4))

                    app_connection.execute(
                        "UPDATE laptop_specs SET ports = '[\"USB-C\"]'::json "
                        "WHERE product_id = (SELECT id FROM products WHERE sku = 'L01')"
                    )
                    with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                        seed_connectivity(app_connection)
                    app_connection.execute(
                        "UPDATE laptop_specs SET ports = '[\"USB-A\", \"USB-C\"]'::json "
                        "WHERE product_id = (SELECT id FROM products WHERE sku = 'L01')"
                    )
                    app_connection.execute(
                        "UPDATE products SET requires_port = 'USB-C' WHERE sku = 'A01'"
                    )
                    with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                        seed_connectivity(app_connection)
                    app_connection.execute(
                        "UPDATE products SET requires_port = 'USB-A' WHERE sku = 'A01'"
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT sku, active FROM products ORDER BY sku"
                        ).fetchall(),
                        active_before_ports,
                    )

                    app_connection.execute("DELETE FROM laptop_specs")
                    app_connection.execute(
                        "DELETE FROM products WHERE sku = ANY(%s)",
                        ([product.sku for product in products],),
                    )
                    app_connection.execute(
                        "DELETE FROM categories WHERE code = ANY(%s)",
                        (sorted({product.category for product in products}),),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(DISTINCT sku) FROM products), "
                            "(SELECT count(*) FROM laptop_specs), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    for table in ("products", "laptop_specs"):
                        self.assertEqual(
                            owner.execute(
                                "SELECT tableowner FROM pg_tables "
                                "WHERE schemaname = 'public' AND tablename = %s",
                                (table,),
                            ).fetchone()[0],
                            self.env["POSTGRES_MIGRATION_USER"],
                        )
                    product_constraint = owner.execute(
                        "SELECT contype FROM pg_constraint "
                        "WHERE conrelid = 'public.products'::regclass "
                        "AND conname = 'ck_products_requires_port'"
                    ).fetchone()
                    spec_constraint = owner.execute(
                        "SELECT contype FROM pg_constraint "
                        "WHERE conrelid = 'public.laptop_specs'::regclass "
                        "AND conname = 'ck_laptop_specs_ports_json_array'"
                    ).fetchone()
                    self.assertEqual((product_constraint, spec_constraint), (("c",), ("c",)))

                self.migrate(target, command.downgrade, "db017_laptop_spec_values")
                with psycopg.connect(url) as app_connection:
                    removed_columns = app_connection.execute(
                        "SELECT count(*) FROM information_schema.columns WHERE "
                        "(table_name = 'products' AND column_name = 'requires_port') OR "
                        "(table_name = 'laptop_specs' AND column_name = 'ports')"
                    ).fetchone()[0]
                    self.assertEqual(removed_columns, 0)
                self.migrate(target, command.upgrade, "head")
                self.migrate(target, command.check)

    def test_db019_inventory_is_one_to_one_nonnegative_and_matches_catalog(self):
        self.assertTrue(revision_is_applied("db019_product_inventory"))
        products = read_catalog()
        self.assertEqual(len(products), 12)
        self.assertTrue(all(product.stock >= 0 for product in products))
        self.assertEqual(
            list(Inventory.__table__.primary_key.columns.keys()), ["product_id"]
        )
        inventory_fk = list(Inventory.__table__.foreign_keys)
        self.assertEqual(len(inventory_fk), 1)
        self.assertEqual(inventory_fk[0].name, "fk_inventory_product_id_products")
        self.assertEqual(inventory_fk[0].target_fullname, "products.id")
        self.assertIs(Inventory.__mapper__.version_id_col, Inventory.__table__.c.version)

        with tempfile.TemporaryDirectory() as directory:
            invalid_catalog = Path(directory) / "negative-stock.csv"
            invalid_catalog.write_text(
                CATALOG_PATH.read_text(encoding="utf-8-sig").replace(
                    "A04,Chuột Sương A,mouse,190000,0,1",
                    "A04,Chuột Sương A,mouse,190000,-1,1",
                    1,
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                ValueError, r"Catalog row 13 \(SKU A04\): stock must be an integer"
            ):
                read_catalog(invalid_catalog)

        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                with psycopg.connect(url, autocommit=True) as app_connection:
                    self.assertEqual(
                        app_connection.execute("SELECT current_user").fetchone()[0],
                        self.env["POSTGRES_APP_USER"],
                    )
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), "
                        "(SELECT count(DISTINCT sku) FROM products), "
                        "(SELECT count(*) FROM inventory), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                    ).fetchone()
                    self.assertEqual(before[:4], (0, 0, 0, 0))
                    self.assertEqual(seed_catalog(app_connection), (3, 12))
                    active_before_inventory = app_connection.execute(
                        "SELECT sku, active FROM products ORDER BY sku"
                    ).fetchall()
                    self.assertEqual(seed_inventory(app_connection), 12)
                    self.assertEqual(seed_inventory(app_connection), 12)

                    stored = app_connection.execute(
                        "SELECT products.sku, inventory.stock, inventory.version, products.active "
                        "FROM inventory JOIN products ON products.id = inventory.product_id "
                        "ORDER BY products.sku"
                    ).fetchall()
                    self.assertEqual(
                        stored,
                        [
                            (product.sku, product.stock, 1, product.active)
                            for product in sorted(products, key=lambda item: item.sku)
                        ],
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT products.sku FROM inventory "
                            "JOIN products ON products.id = inventory.product_id "
                            "WHERE inventory.stock = 0 ORDER BY products.sku"
                        ).fetchall(),
                        [
                            (product.sku,)
                            for product in sorted(products, key=lambda item: item.sku)
                            if product.stock == 0
                        ],
                    )
                    l02_id = app_connection.execute(
                        "SELECT id FROM products WHERE sku = 'L02'"
                    ).fetchone()[0]
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE inventory SET stock = -1 WHERE product_id = %s", (l02_id,)
                        )
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE inventory SET version = 0 WHERE product_id = %s", (l02_id,)
                        )
                    with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                        app_connection.execute(
                            "INSERT INTO inventory (product_id, stock) VALUES (%s, 1)",
                            (uuid4(),),
                        )
                    with self.assertRaises(psycopg.errors.UniqueViolation):
                        app_connection.execute(
                            "INSERT INTO inventory (product_id, stock) VALUES (%s, 1)",
                            (l02_id,),
                        )

                    with app_connection.transaction(force_rollback=True):
                        self.assertEqual(
                            app_connection.execute(
                                "UPDATE inventory SET stock = 2 WHERE product_id = %s "
                                "RETURNING stock, version", (l02_id,)
                            ).fetchone(),
                            (2, 2),
                        )
                        with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                            seed_inventory(app_connection)

                    with patch.dict(
                        os.environ,
                        {**self.env, "INTENTSHOP_DB_TARGET": target.lower()},
                    ), get_session_factory()() as db:
                        inventory = db.get(Inventory, l02_id)
                        self.assertIsNotNone(inventory)
                        assert inventory is not None
                        self.assertEqual((inventory.stock, inventory.version), (1, 1))
                        inventory.stock = 2
                        db.commit()
                        db.refresh(inventory)
                        self.assertEqual((inventory.stock, inventory.version), (2, 2))

                    with patch.dict(
                        os.environ,
                        {**self.env, "INTENTSHOP_DB_TARGET": target.lower()},
                    ):
                        factory = get_session_factory()
                        with factory() as winner, factory() as stale:
                            winning_inventory = winner.get(Inventory, l02_id)
                            stale_inventory = stale.get(Inventory, l02_id)
                            self.assertIsNotNone(winning_inventory)
                            self.assertIsNotNone(stale_inventory)
                            assert winning_inventory is not None and stale_inventory is not None
                            self.assertEqual(
                                (winning_inventory.version, stale_inventory.version), (2, 2)
                            )
                            winning_inventory.stock = 3
                            winner.commit()
                            winner.refresh(winning_inventory)
                            self.assertEqual(winning_inventory.version, 3)
                            stale_inventory.stock = 4
                            with self.assertRaises(StaleDataError):
                                stale.commit()
                            stale.rollback()

                    final_l02 = app_connection.execute(
                        "SELECT stock, version FROM inventory WHERE product_id = %s", (l02_id,)
                    ).fetchone()
                    self.assertEqual(final_l02, (3, 3))
                    with factory() as stale:
                        previous = stale.get(Inventory, l02_id)
                        self.assertEqual(previous.version, 3)
                        app_connection.execute(
                            "UPDATE inventory SET stock = 4 WHERE product_id = %s", (l02_id,)
                        )
                        previous.stock = 5
                        with self.assertRaises(StaleDataError):
                            stale.commit()
                        stale.rollback()
                        self.assertEqual((previous.stock, previous.version), (4, 4))
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        app_connection.execute(
                            "UPDATE inventory SET version = 1 WHERE product_id = %s", (l02_id,)
                        )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT sku, active FROM products ORDER BY sku"
                        ).fetchall(),
                        active_before_inventory,
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*) FROM inventory "
                            "JOIN products ON products.id = inventory.product_id "
                            "JOIN categories ON categories.id = products.category_id "
                            "WHERE categories.code IS NULL"
                        ).fetchone()[0],
                        0,
                    )

                    with psycopg.connect(migration_url, autocommit=True) as owner:
                        owner.execute(
                            "DELETE FROM stock_movements "
                            "WHERE operation_key LIKE 'opening:catalog-v3:%'"
                        )
                    app_connection.execute("DELETE FROM inventory")
                    app_connection.execute(
                        "DELETE FROM products WHERE sku = ANY(%s)",
                        ([product.sku for product in products],),
                    )
                    app_connection.execute(
                        "DELETE FROM categories WHERE code = ANY(%s)",
                        (sorted({product.category for product in products}),),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(DISTINCT sku) FROM products), "
                            "(SELECT count(*) FROM inventory), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'inventory'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    self.assertEqual(
                        dict(
                            owner.execute(
                                "SELECT conname, contype FROM pg_constraint "
                                "WHERE conrelid = 'public.inventory'::regclass"
                            ).fetchall()
                        ),
                        {
                            "pk_inventory": "p",
                            "fk_inventory_product_id_products": "f",
                            "ck_inventory_stock_nonnegative": "c",
                            "ck_inventory_version_positive": "c",
                        },
                    )

                self.migrate(target, command.downgrade, "db018_explicit_ports")
                with psycopg.connect(url) as app_connection:
                    self.assertIsNone(
                        app_connection.execute(
                            "SELECT to_regclass('public.inventory')"
                        ).fetchone()[0]
                    )
                self.migrate(target, command.upgrade, "head")
                self.migrate(target, command.check)

    def test_db020_stock_movements_are_reasoned_and_idempotent(self):
        self.assertTrue(revision_is_applied("db020_stock_movements"))
        products = read_catalog()
        self.assertEqual(
            list(StockMovement.__table__.primary_key.columns.keys()), ["id"]
        )
        self.assertEqual(
            {column.name for column in StockMovement.__table__.columns},
            {
                "id",
                "product_id",
                "order_item_id",
                "delta",
                "movement_type",
                "reason",
                "operation_key",
                "created_at",
            },
        )
        movement_fks = list(StockMovement.__table__.foreign_keys)
        self.assertEqual(len(movement_fks), 1)
        self.assertEqual(
            (movement_fks[0].name, movement_fks[0].target_fullname),
            ("fk_stock_movements_product_id_products", "products.id"),
        )

        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                url = self.env["DATABASE_URL_" + target]
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                with psycopg.connect(url, autocommit=True) as app_connection:
                    self.assertEqual(
                        app_connection.execute("SELECT current_user").fetchone()[0],
                        self.env["POSTGRES_APP_USER"],
                    )
                    before = app_connection.execute(
                        "SELECT (SELECT count(*) FROM categories), "
                        "(SELECT count(*) FROM products), "
                        "(SELECT count(*) FROM inventory), "
                        "(SELECT count(*) FROM stock_movements), "
                        "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                    ).fetchone()
                    self.assertEqual(before[:4], (0, 0, 0, 0))
                    self.assertEqual(seed_catalog(app_connection), (3, 12))
                    l02_id = app_connection.execute(
                        "SELECT id FROM products WHERE sku = 'L02'"
                    ).fetchone()[0]
                    params = dict(
                        product_id=l02_id, delta=2, movement_type="adjustment",
                        reason="DB-020 idempotency regression",
                        operation_key="db020-identical-operation",
                    )
                    with patch.dict(
                        os.environ, {**self.env, "INTENTSHOP_DB_TARGET": target.lower()}
                    ), get_session_factory().begin() as db:
                        # The caller handles the error and still commits the outer transaction.
                        with self.assertRaises(LookupError):
                            record_stock_movement(db, **params)
                    self.assertEqual(
                        app_connection.execute("SELECT count(*) FROM stock_movements").fetchone(),
                        (0,),
                    )
                    self.assertEqual(seed_inventory(app_connection), 12)
                    initial = app_connection.execute(
                        "SELECT products.sku, products.active, inventory.stock, inventory.version "
                        "FROM products JOIN inventory ON inventory.product_id = products.id "
                        "ORDER BY products.sku"
                    ).fetchall()
                    self.assertEqual(
                        initial,
                        [
                            (product.sku, product.active, product.stock, 1)
                            for product in sorted(products, key=lambda item: item.sku)
                        ],
                    )
                    l05_id = app_connection.execute(
                        "SELECT id FROM products WHERE sku = 'L05'"
                    ).fetchone()[0]

                with patch.dict(
                    os.environ,
                    {**self.env, "INTENTSHOP_DB_TARGET": target.lower()},
                ):
                    factory = get_session_factory()

                    start = Barrier(2, timeout=15)

                    def apply_same_operation():
                        with factory.begin() as db:
                            db.connection()
                            start.wait()
                            movement, applied = record_stock_movement(db, **params)
                            return movement.id, applied

                    with ThreadPoolExecutor(max_workers=2) as executor:
                        replay_results = list(executor.map(lambda _index: apply_same_operation(), range(2)))
                    self.assertEqual(len({movement_id for movement_id, _applied in replay_results}), 1)
                    self.assertEqual(sum(applied for _movement_id, applied in replay_results), 1)

                    with factory.begin() as db:
                        replay, applied = record_stock_movement(db, **params)
                        self.assertEqual((replay.id, applied), (replay_results[0][0], False))
                        for change in (
                            {"product_id": l05_id}, {"delta": 9}, {"reason": "different"},
                            {"movement_type": "other"}, {"order_item_id": uuid4()},
                        ):
                            with self.assertRaises(StockMovementKeyReuseError):
                                record_stock_movement(db, **(params | change))
                        for change in (
                            {"delta": 1.5}, {"delta": True}, {"reason": "\t"},
                            {"reason": None}, {"movement_type": "adjustment "},
                        ):
                            with self.assertRaises(ValueError):
                                record_stock_movement(
                                    db, **(params | {"operation_key": "db020-bad"} | change)
                                )

                    with self.assertRaises(IntegrityError):
                        with factory.begin() as db:
                            record_stock_movement(
                                db,
                                product_id=l05_id,
                                delta=-1,
                                movement_type="adjustment",
                                reason="must preserve nonnegative stock",
                                operation_key="db020-rejected-negative-balance",
                            )

                with psycopg.connect(url, autocommit=True) as app_connection:
                    l02_balance = app_connection.execute(
                        "SELECT stock, version FROM inventory WHERE product_id = %s", (l02_id,)
                    ).fetchone()
                    self.assertEqual(l02_balance, (3, 2))
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT stock, version FROM inventory WHERE product_id = %s", (l05_id,)
                        ).fetchone(),
                        (0, 1),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*), sum(delta) FROM stock_movements "
                            "WHERE operation_key = 'db020-identical-operation'"
                        ).fetchone(),
                        (1, 2),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*) FROM stock_movements "
                            "WHERE operation_key = 'db020-rejected-negative-balance'"
                        ).fetchone()[0],
                        0,
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*) FROM stock_movements WHERE delta = 0"
                        ).fetchone()[0],
                        0,
                    )

                    def invalid_movement(
                        *,
                        product_id=l02_id,
                        delta=1,
                        movement_type="adjustment",
                        reason="valid reason",
                        operation_key="db020-invalid-case",
                    ):
                        app_connection.execute(
                            "INSERT INTO stock_movements "
                            "(product_id, delta, movement_type, reason, operation_key) "
                            "VALUES (%s, %s, %s, %s, %s)",
                            (product_id, delta, movement_type, reason, operation_key),
                        )

                    for invalid_values in (
                        {"delta": 0, "operation_key": "db020-zero-delta"},
                        {"movement_type": " ", "operation_key": "db020-blank-type"},
                        {"reason": "  ", "operation_key": "db020-blank-reason"},
                        {"operation_key": " "},
                        {"operation_key": "\t"},
                        {"operation_key": "db020-identical-operation "},
                        {"movement_type": "sale\n"},
                        {"reason": "\r\n\t"},
                    ):
                        with self.assertRaises(psycopg.errors.CheckViolation):
                            invalid_movement(**invalid_values)
                    with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                        invalid_movement(product_id=uuid4(), operation_key="db020-unknown-product")
                    with self.assertRaises(psycopg.errors.UniqueViolation):
                        invalid_movement(operation_key="db020-identical-operation")

                    with self.assertRaises(psycopg.errors.UniqueViolation):
                        with psycopg.connect(url) as validation:
                            order_item_id = uuid4()
                            validation.execute(
                                "INSERT INTO stock_movements "
                                "(product_id, order_item_id, delta, movement_type, reason, operation_key) "
                                "VALUES (%s, %s, -1, 'sale', 'first sale', 'db020-sale-first')",
                                (l02_id, order_item_id),
                            )
                            validation.execute(
                                "INSERT INTO stock_movements "
                                "(product_id, order_item_id, delta, movement_type, reason, operation_key) "
                                "VALUES (%s, %s, -1, 'sale', 'duplicate sale', 'db020-sale-second')",
                                (l02_id, order_item_id),
                            )

                    self.assertEqual(
                        app_connection.execute(
                            "SELECT sku, active, inventory.stock "
                            "FROM products JOIN inventory ON inventory.product_id = products.id "
                            "ORDER BY sku"
                        ).fetchall(),
                        [
                            (product.sku, product.active, product.stock + (2 if product.sku == "L02" else 0))
                            for product in sorted(products, key=lambda item: item.sku)
                        ],
                    )
                    for statement in (
                        "UPDATE stock_movements SET operation_key = 'rewritten'",
                        "DELETE FROM stock_movements",
                    ):
                        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                            app_connection.execute(statement)

                    # Two distinct keys compete for the final unit. The rejected key
                    # must not be written, and replaying the winner must work at zero.
                    start = Barrier(2, timeout=15)

                    def withdraw(key):
                        with factory.begin() as db:
                            db.connection()
                            start.wait()
                            try:
                                _, applied = record_stock_movement(
                                    db, **(params | {"delta": -3, "operation_key": key})
                                )
                            except IntegrityError as error:
                                self.assertEqual(
                                    error.orig.diag.constraint_name, "ck_inventory_stock_nonnegative"
                                )
                                return False
                            return applied

                    keys = ["db020-withdraw-a", "db020-withdraw-b"]
                    with ThreadPoolExecutor(max_workers=2) as executor:
                        results = list(executor.map(withdraw, keys))
                    self.assertCountEqual(results, [True, False])
                    with factory.begin() as db:
                        _, applied = record_stock_movement(
                            db, **(params | {"delta": -3, "operation_key": keys[results.index(True)]})
                        )
                        self.assertFalse(applied)
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT i.stock, i.version, count(m.id), sum(m.delta) "
                            "FROM inventory i JOIN stock_movements m ON i.product_id=m.product_id "
                            "WHERE i.product_id=%s GROUP BY i.product_id", (l02_id,)
                        ).fetchone(),
                        (0, 3, 3, 0),
                    )
                    with psycopg.connect(migration_url) as owner:
                        owner.execute(
                            "DELETE FROM stock_movements WHERE operation_key LIKE "
                            "'opening:catalog-v3:%%' OR operation_key = ANY(%s)",
                            (keys + [params["operation_key"]],),
                        )
                    app_connection.execute("DELETE FROM inventory")
                    app_connection.execute(
                        "DELETE FROM products WHERE sku = ANY(%s)",
                        ([product.sku for product in products],),
                    )
                    app_connection.execute(
                        "DELETE FROM categories WHERE code = ANY(%s)",
                        (sorted({product.category for product in products}),),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(*) FROM inventory), "
                            "(SELECT count(*) FROM stock_movements), "
                            "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
                        ).fetchone(),
                        before,
                    )

                with psycopg.connect(migration_url, autocommit=True) as owner:
                    self.assertEqual(
                        owner.execute(
                            "SELECT tableowner FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = 'stock_movements'"
                        ).fetchone()[0],
                        self.env["POSTGRES_MIGRATION_USER"],
                    )
                    constraints = dict(
                        owner.execute(
                            "SELECT conname, contype FROM pg_constraint "
                            "WHERE conrelid = 'public.stock_movements'::regclass"
                        ).fetchall()
                    )
                    self.assertEqual(
                        constraints,
                        {
                            "pk_stock_movements": "p",
                            "fk_stock_movements_product_id_products": "f",
                            "uq_stock_movements_operation_key": "u",
                            "uq_stock_movements_order_item_type": "u",
                            "ck_stock_movements_delta_nonzero": "c",
                            "ck_stock_movements_type_nonblank": "c",
                            "ck_stock_movements_reason_nonblank": "c",
                            "ck_stock_movements_operation_key_nonblank": "c",
                            "ck_stock_movements_text": "c",
                        },
                    )

                self.migrate(target, command.downgrade, "db019_product_inventory")
                with psycopg.connect(url) as app_connection:
                    self.assertIsNone(
                        app_connection.execute(
                            "SELECT to_regclass('public.stock_movements')"
                        ).fetchone()[0]
                    )
                self.migrate(target, command.upgrade, "head")
                self.migrate(target, command.check)

    def test_db020_review_combined_seed_and_populated_migration(self):
        for target in ("DEV", "TEST"):
            with self.subTest(target=target), psycopg.connect(
                self.env["DATABASE_URL_" + target], autocommit=True
            ) as conn:
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]

                def snapshot():
                    return conn.execute(
                        "SELECT p.sku, p.version, p.active, p.requires_port, s.ram_gb, s.ssd_gb, "
                        "s.gpu_type, s.vram_gb, s.weight_g, s.ports, s.product_id, i.stock, i.version "
                        "FROM products p LEFT JOIN laptop_specs s ON s.product_id=p.id "
                        "LEFT JOIN inventory i ON i.product_id=p.id ORDER BY p.sku"
                    ).fetchall()

                def seed_all(**overrides):
                    return subprocess.run(
                        [sys.executable, "-X", "utf8", "-B", "infra/scripts/seed_catalog.py",
                         "--target", target.lower(), "--include-connectivity", "--include-inventory"],
                        cwd=ROOT, env={**self.env, **overrides}, capture_output=True, text=True,
                        encoding="utf-8", timeout=30, check=False,
                    )

                self.assertEqual(snapshot(), [])
                url_name = "DATABASE_URL_" + target
                bad_url = self.env[url_name] + "?unknown_fixture_option=1"
                rejected_connection = seed_all(**{url_name: bad_url})
                self.assertNotEqual(rejected_connection.returncode, 0)
                self.assertIn("Catalog seed failed", rejected_connection.stderr)
                self.assertNotIn(
                    self.env["POSTGRES_APP_PASSWORD"],
                    rejected_connection.stdout + rejected_connection.stderr,
                )
                seed_catalog(conn)
                with conn.transaction(force_rollback=True):
                    conn.execute(
                        "UPDATE products SET source='other', is_synthetic=false WHERE sku='L08'"
                    )
                    for seed in (seed_laptop_specs, seed_inventory):
                        with self.assertRaisesRegex(RuntimeError, "L08.*refusing to overwrite"):
                            seed(conn)
                    self.assertEqual(conn.execute(
                        "SELECT (SELECT count(*) FROM laptop_specs), (SELECT count(*) FROM inventory)"
                    ).fetchone(), (0, 0))

                # The last CSV row conflicts after the CLI has processed specs and ports.
                conn.execute("INSERT INTO inventory(product_id,stock) SELECT id,1 FROM products "
                             "WHERE sku='A04'")
                before = snapshot()
                failed = seed_all()
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("Existing inventory for SKU A04", failed.stderr)
                self.assertEqual(snapshot(), before)
                conn.execute("DELETE FROM inventory WHERE product_id=(SELECT id FROM products "
                             "WHERE sku='A04')")
                self.assertEqual(seed_all().returncode, 0)
                seeded = snapshot()
                self.assertEqual(len(seeded), 12)
                self.assertEqual(sum(row[-2] for row in seeded), 29)
                self.assertEqual(sum(row[4] is not None for row in seeded), 8)
                self.assertEqual(sum(row[3] is not None for row in seeded), 4)
                self.assertEqual(seed_all().returncode, 0)
                self.assertEqual(snapshot(), seeded)

                self.migrate(target, command.downgrade, "db020_stock_movements")
                self.assertEqual(snapshot(), seeded)
                conn.execute("INSERT INTO laptop_specs(product_id) SELECT id FROM products "
                             "WHERE sku='A01'")
                invalid = snapshot()
                self.assertNotEqual(invalid, seeded)
                with self.assertRaises(IntegrityError) as rejected:
                    self.migrate(target, command.upgrade, "head")
                self.assertEqual(rejected.exception.orig.sqlstate, "23514")
                self.assertEqual(snapshot(), invalid)
                conn.execute("DELETE FROM laptop_specs WHERE product_id=(SELECT id FROM products "
                             "WHERE sku='A01')")
                self.migrate(target, command.upgrade, "head")
                self.migrate(target, command.check)
                self.assertEqual(snapshot(), seeded)
                with psycopg.connect(migration_url, autocommit=True) as owner:
                    owner.execute("DELETE FROM stock_movements")
                with conn.transaction():
                    conn.execute("DELETE FROM inventory")
                    conn.execute("DELETE FROM laptop_specs")
                    conn.execute("DELETE FROM products")
                    conn.execute("DELETE FROM categories WHERE code IN ('laptop','mouse','keyboard')")
                self.assertEqual(snapshot(), [])

    def test_db021_read_sample_catalog_matches_dictionary(self):
        products = read_catalog()
        self.assertEqual(len(products), 12)
        self.assertEqual(sum(product.category == "laptop" for product in products), 8)
        self.assertEqual(sum(product.category != "laptop" for product in products), 4)
        self.assertEqual(sum(product.stock for product in products), 29)

        for target in ("DEV", "TEST"):
            with self.subTest(target=target), psycopg.connect(
                self.env["DATABASE_URL_" + target]
            ) as conn:
                with conn.transaction(force_rollback=True):
                    self.assertEqual(seed_catalog(conn), (3, 12))
                    self.assertEqual(seed_laptop_specs(conn), 8)
                    self.assertEqual(seed_connectivity(conn), (8, 4))
                    self.assertEqual(seed_inventory(conn), 12)

                    rows = conn.execute(
                        "SELECT p.sku, p.name, c.code, p.price_vnd, p.active, p.source, "
                        "p.is_synthetic, p.requires_port, s.ram_gb, s.ssd_gb, s.weight_g, "
                        "s.gpu_type, s.vram_gb, s.ports, i.stock, i.version "
                        "FROM products p JOIN categories c ON c.id=p.category_id "
                        "LEFT JOIN laptop_specs s ON s.product_id=p.id "
                        "JOIN inventory i ON i.product_id=p.id ORDER BY p.sku"
                    ).fetchall()
                    expected = [
                        (
                            product.sku,
                            product.name,
                            product.category,
                            product.price_vnd,
                            product.active,
                            SOURCE_PROVENANCE,
                            True,
                            product.requires_port,
                            product.ram_gb,
                            product.ssd_gb,
                            product.weight_g,
                            product.gpu_type,
                            product.vram_gb,
                            list(product.ports) if product.ports is not None else None,
                            product.stock,
                            1,
                        )
                        for product in sorted(products, key=lambda item: item.sku)
                    ]
                    self.assertEqual(rows, expected)
                    self.assertEqual(
                        conn.execute(
                            "SELECT count(*), count(DISTINCT p.sku), count(s.product_id), "
                            "count(i.product_id) FROM products p "
                            "LEFT JOIN laptop_specs s ON s.product_id=p.id "
                            "LEFT JOIN inventory i ON i.product_id=p.id"
                        ).fetchone(),
                        (12, 12, 8, 12),
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT c.code, count(*), sum(i.stock) "
                            "FROM products p JOIN categories c ON c.id=p.category_id "
                            "JOIN inventory i ON i.product_id=p.id "
                            "GROUP BY c.code ORDER BY c.code"
                        ).fetchall(),
                        [("keyboard", 1, 3), ("laptop", 8, 20), ("mouse", 3, 6)],
                    )

    def test_db022_foreign_keys_reject_unmatched_import_references(self):
        probes = (
            (
                "fk_products_category_id_categories",
                "INSERT INTO products (category_id, sku, name) VALUES (%s, %s, %s)",
                (uuid4(), "db022-orphan-category", "FK probe"),
            ),
            (
                "fk_laptop_specs_product_id_products",
                "INSERT INTO laptop_specs (product_id) VALUES (%s)",
                (uuid4(),),
            ),
            (
                "fk_inventory_product_id_products",
                "INSERT INTO inventory (product_id, stock) VALUES (%s, 1)",
                (uuid4(),),
            ),
            (
                "fk_stock_movements_product_id_products",
                "INSERT INTO stock_movements (product_id, delta, movement_type, reason, operation_key) "
                "VALUES (%s, 1, 'opening', 'FK probe', 'db022-orphan-opening')",
                (uuid4(),),
            ),
        )
        for target in ("DEV", "TEST"):
            with self.subTest(target=target), psycopg.connect(
                self.env["DATABASE_URL_" + target]
            ) as conn:
                with conn.transaction(force_rollback=True):
                    for constraint_name, query, params in probes:
                        with self.subTest(constraint=constraint_name):
                            with self.assertRaises(psycopg.errors.ForeignKeyViolation) as caught:
                                with conn.transaction():
                                    conn.execute(query, params)
                            self.assertEqual(caught.exception.diag.constraint_name, constraint_name)
                    self.assertEqual(
                        conn.execute(
                            "SELECT (SELECT count(*) FROM products), "
                            "(SELECT count(*) FROM laptop_specs), "
                            "(SELECT count(*) FROM inventory), "
                            "(SELECT count(*) FROM stock_movements)"
                        ).fetchone(),
                        (0, 0, 0, 0),
                    )

    def test_db023_seed_catalog_rolls_back_after_last_inventory_failure(self):
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                target_name = target.lower()
                migration_url = self.env["DATABASE_MIGRATION_URL_" + target]
                app_url = self.env["DATABASE_URL_" + target]
                with psycopg.connect(migration_url, autocommit=True) as migration_db:
                    migration_db.execute(
                        "CREATE FUNCTION db023_reject_a04_inventory() RETURNS trigger "
                        "LANGUAGE plpgsql AS $$ BEGIN "
                        "IF (SELECT sku FROM products WHERE id=NEW.product_id) = 'A04' THEN "
                        "RAISE EXCEPTION USING ERRCODE='P0001', "
                        "MESSAGE='DB-023 injected late failure'; END IF; RETURN NEW; END; $$"
                    )
                    migration_db.execute(
                        "CREATE TRIGGER db023_reject_a04_inventory BEFORE INSERT ON inventory "
                        "FOR EACH ROW EXECUTE FUNCTION db023_reject_a04_inventory()"
                    )

                command = [
                    sys.executable,
                    "-X",
                    "utf8",
                    "-B",
                    "infra/scripts/seed_catalog.py",
                    "--target",
                    target_name,
                    "--include-connectivity",
                    "--include-inventory",
                ]
                try:
                    failed = subprocess.run(
                        command,
                        cwd=ROOT,
                        env=self.env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        timeout=30,
                        check=False,
                    )
                    self.assertNotEqual(failed.returncode, 0)
                    self.assertIn("Catalog seed failed (P0001).", failed.stderr)
                    with psycopg.connect(app_url) as app_connection:
                        self.assertEqual(
                            app_connection.execute(
                                "SELECT (SELECT count(*) FROM categories), "
                                "(SELECT count(*) FROM products), "
                                "(SELECT count(*) FROM laptop_specs), "
                                "(SELECT count(*) FROM inventory), "
                                "(SELECT count(*) FROM stock_movements)"
                            ).fetchone(),
                            (0, 0, 0, 0, 0),
                        )
                finally:
                    with psycopg.connect(migration_url, autocommit=True) as migration_db:
                        migration_db.execute(
                            "DROP TRIGGER IF EXISTS db023_reject_a04_inventory ON inventory"
                        )
                        migration_db.execute(
                            "DROP FUNCTION IF EXISTS db023_reject_a04_inventory()"
                        )

                recovered = subprocess.run(
                    command,
                    cwd=ROOT,
                    env=self.env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=30,
                    check=False,
                )
                self.assertEqual(recovered.returncode, 0, recovered.stderr)
                self.assertIn("seeded and verified 12 synthetic products", recovered.stdout)
                with psycopg.connect(app_url) as app_connection:
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT (SELECT count(*) FROM categories), "
                            "(SELECT count(*) FROM products), "
                            "(SELECT count(*) FROM laptop_specs), "
                            "(SELECT count(*) FROM inventory), "
                            "(SELECT coalesce(sum(stock),0) FROM inventory), "
                            "(SELECT count(*) FROM stock_movements)"
                        ).fetchone(),
                        (3, 12, 8, 12, 29, 10),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*) FROM stock_movements WHERE movement_type='opening'"
                        ).fetchone()[0],
                        10,
                    )
                with psycopg.connect(migration_url, autocommit=True) as migration_db:
                    migration_db.execute("DELETE FROM stock_movements")
                with psycopg.connect(app_url, autocommit=True) as app_connection:
                    app_connection.execute("DELETE FROM inventory")
                    app_connection.execute("DELETE FROM laptop_specs")
                    app_connection.execute("DELETE FROM products")
                    app_connection.execute("DELETE FROM categories")

    def test_db024_opening_movements_are_idempotent_for_initial_inventory(self):
        products = read_catalog()
        for target in ("DEV", "TEST"):
            with self.subTest(target=target):
                target_name = target.lower()
                app_url = self.env["DATABASE_URL_" + target]

                def seed_all():
                    return subprocess.run(
                        [
                            sys.executable,
                            "-X",
                            "utf8",
                            "-B",
                            "infra/scripts/seed_catalog.py",
                            "--target",
                            target_name,
                            "--include-connectivity",
                            "--include-inventory",
                        ],
                        cwd=ROOT,
                        env=self.env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        timeout=30,
                        check=False,
                    )

                def snapshot(connection):
                    return connection.execute(
                        "SELECT p.sku, i.stock, i.version, m.id, m.delta, m.movement_type, "
                        "m.reason, m.operation_key "
                        "FROM products p JOIN inventory i ON i.product_id=p.id "
                        "LEFT JOIN stock_movements m ON m.product_id=p.id "
                        "ORDER BY p.sku, m.operation_key"
                    ).fetchall()

                if target_name == "test":
                    with psycopg.connect(app_url) as legacy:
                        self.assertEqual(seed_catalog(legacy), (3, 12))
                        self.assertEqual(seed_laptop_specs(legacy), 8)
                        self.assertEqual(seed_connectivity(legacy), (8, 4))
                        for product in products:
                            product_id = legacy.execute(
                                "SELECT id FROM products WHERE sku=%s", (product.sku,)
                            ).fetchone()[0]
                            legacy.execute(
                                "INSERT INTO inventory (product_id, stock) VALUES (%s, %s)",
                                (product_id, product.stock),
                            )
                        self.assertEqual(
                            legacy.execute("SELECT count(*) FROM stock_movements").fetchone()[0],
                            0,
                        )

                # Two independent clients start the same import on an empty or legacy DB.
                start = Barrier(2, timeout=15)

                def concurrent_seed():
                    start.wait()
                    return seed_all()

                with ThreadPoolExecutor(max_workers=2) as pool:
                    runs = [pool.submit(concurrent_seed) for _ in range(2)]
                    for run in runs:
                        result = run.result()
                        self.assertEqual(result.returncode, 0, result.stderr)
                with psycopg.connect(app_url, autocommit=True) as app_connection:
                    first = snapshot(app_connection)
                    self.assertEqual(len(first), 12)
                    expected_by_sku = {
                        product.sku: (
                            product.stock,
                            1,
                            product.stock if product.stock else None,
                            OPENING_MOVEMENT_TYPE if product.stock else None,
                            OPENING_MOVEMENT_REASON if product.stock else None,
                            f"opening:catalog-v3:{product.sku}" if product.stock else None,
                        )
                        for product in products
                    }
                    for row in first:
                        sku, stock, version, movement_id, delta, movement_type, reason, key = row
                        expected = expected_by_sku[sku]
                        self.assertEqual(
                            (stock, version, delta, movement_type, reason, key), expected
                        )
                        self.assertEqual(movement_id is not None, stock > 0)
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT count(*), coalesce(sum(delta), 0) FROM stock_movements"
                        ).fetchone(),
                        (10, 29),
                    )
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT i.stock, i.version, m.delta, m.operation_key "
                            "FROM inventory i JOIN products p ON p.id=i.product_id "
                            "JOIN stock_movements m ON m.product_id=p.id WHERE p.sku='L02'"
                        ).fetchone(),
                        (1, 1, 1, "opening:catalog-v3:L02"),
                    )

                second_run = seed_all()
                self.assertEqual(second_run.returncode, 0, second_run.stderr)
                with psycopg.connect(app_url, autocommit=True) as app_connection:
                    self.assertEqual(snapshot(app_connection), first)
                    self.assertEqual(
                        app_connection.execute(
                            "SELECT i.stock, i.version, count(m.id), coalesce(sum(m.delta), 0) "
                            "FROM products p JOIN inventory i ON i.product_id=p.id "
                            "LEFT JOIN stock_movements m ON m.product_id=p.id "
                            "WHERE p.sku='L02' GROUP BY i.stock, i.version"
                        ).fetchone(),
                        (1, 1, 1, 1),
                    )

                with psycopg.connect(self.env["DATABASE_MIGRATION_URL_" + target],
                                     autocommit=True) as migration_db:
                    migration_db.execute("DELETE FROM stock_movements")
                with psycopg.connect(app_url, autocommit=True) as app_connection:
                    app_connection.execute("DELETE FROM inventory")
                    app_connection.execute("DELETE FROM laptop_specs")
                    app_connection.execute("DELETE FROM products")
                    app_connection.execute("DELETE FROM categories")

    def test_db024_offsetting_entries_do_not_mask_invalid_openings(self):
        for target in ("DEV", "TEST"):
            with self.subTest(target=target), psycopg.connect(
                self.env["DATABASE_URL_" + target]
            ) as conn, conn.transaction(force_rollback=True):
                seed_catalog(conn)
                for sku, first_type, seeded in (
                    ("L02", "opening", False),
                    ("L02", "adjustment", False),
                    ("L02", "opening", True),
                    ("L05", "opening", True),
                ):
                    with (
                        self.subTest(sku=sku, first_type=first_type, seeded=seeded),
                        conn.transaction(force_rollback=True),
                    ):
                        if seeded:
                            seed_inventory(conn)
                        else:
                            conn.execute(
                                "INSERT INTO inventory(product_id, stock) "
                                "SELECT id, 1 FROM products WHERE sku='L02'"
                            )
                        conn.execute(
                            "INSERT INTO stock_movements "
                            "(product_id, delta, movement_type, reason, operation_key) "
                            "SELECT p.id, x.delta, x.kind, 'review', x.key FROM products p "
                            "CROSS JOIN (VALUES (1, %s, 'probe-in'), (-1, 'adjustment', 'probe-out')) "
                            "AS x(delta, kind, key) WHERE p.sku=%s",
                            (first_type, sku),
                        )
                        with self.assertRaisesRegex(RuntimeError, rf"SKU {sku} .*opening"):
                            seed_inventory(conn)
                        self.assertEqual(
                            conn.execute(
                                "SELECT (SELECT count(*) FROM inventory), "
                                "(SELECT count(*) FROM stock_movements)"
                            ).fetchone(),
                            (12, 12) if seeded else (1, 2),
                        )

                # Legitimate adjustments after a valid opening can cancel each other.
                seed_inventory(conn)
                conn.execute(
                    "INSERT INTO stock_movements "
                    "(product_id, delta, movement_type, reason, operation_key) "
                    "SELECT p.id, x.delta, 'adjustment', 'review', p.sku || x.key FROM products p "
                    "CROSS JOIN (VALUES (1, 'in'), (-1, 'out')) AS x(delta, key) "
                    "WHERE p.sku IN ('L02', 'L05')"
                )
                self.assertEqual(seed_inventory(conn), 12)
                self.assertEqual(conn.execute(
                    "SELECT count(*), count(*) FILTER (WHERE movement_type='opening'), sum(delta) "
                    "FROM stock_movements"
                ).fetchone(), (14, 10, 29))

    def test_db025_frozen_catalog_restores_exact_states_and_specs(self):
        products = read_catalog()
        skus = [product.sku for product in products]
        categories = sorted({product.category for product in products})
        self.assertEqual(verify_catalog_snapshot(), "catalog-small-v1")

        def remove_fixture(target_key, selected):
            with psycopg.connect(
                self.env["DATABASE_MIGRATION_URL_" + target_key], autocommit=True
            ) as migration_db:
                migration_db.execute(
                    "DELETE FROM stock_movements WHERE product_id IN "
                    "(SELECT id FROM products WHERE sku = ANY(%s))",
                    (selected,),
                )
            with psycopg.connect(
                self.env["DATABASE_URL_" + target_key], autocommit=True
            ) as app_connection:
                app_connection.execute(
                    "DELETE FROM inventory WHERE product_id IN "
                    "(SELECT id FROM products WHERE sku = ANY(%s))",
                    (selected,),
                )
                app_connection.execute(
                    "DELETE FROM laptop_specs WHERE product_id IN "
                    "(SELECT id FROM products WHERE sku = ANY(%s))",
                    (selected,),
                )
                app_connection.execute("DELETE FROM products WHERE sku = ANY(%s)", (selected,))
                if selected == skus:
                    app_connection.execute("DELETE FROM categories WHERE code = ANY(%s)", (categories,))

        def snapshot(connection):
            return connection.execute(
                "SELECT p.sku, p.name, c.code, p.price_vnd, p.active, i.stock, "
                "s.ram_gb, s.ssd_gb, s.gpu_type, s.weight_g, s.vram_gb, s.ports, "
                "p.requires_port, i.version, m.delta, m.movement_type, m.operation_key FROM products p "
                "JOIN categories c ON c.id=p.category_id "
                "LEFT JOIN inventory i ON i.product_id=p.id "
                "LEFT JOIN laptop_specs s ON s.product_id=p.id "
                "LEFT JOIN stock_movements m ON m.product_id=p.id ORDER BY p.sku"
            ).fetchall()

        expected = {
            product.sku: (
                product.name,
                product.category,
                product.price_vnd,
                product.active,
                product.stock,
                product.ram_gb,
                product.ssd_gb,
                product.gpu_type,
                product.weight_g,
                product.vram_gb,
                list(product.ports) if product.ports is not None else None,
                product.requires_port,
                1,
                product.stock or None,
                "opening" if product.stock else None,
                f"opening:catalog-v3:{product.sku}" if product.stock else None,
            )
            for product in products
        }

        for target in ("DEV", "TEST"):
            target_name = target.lower()
            with self.subTest(target=target):
                with psycopg.connect(self.env["DATABASE_URL_" + target]) as before:
                    self.assertEqual(snapshot(before), [])
                try:
                    if target == "TEST":
                        with psycopg.connect(
                            self.env["DATABASE_URL_TEST"], autocommit=True
                        ) as legacy:
                            self.assertEqual(seed_catalog(legacy), (3, 12))
                            self.assertEqual(seed_laptop_specs(legacy), 8)
                            self.assertEqual(seed_connectivity(legacy), (8, 4))
                            for product in products:
                                product_id = legacy.execute(
                                    "SELECT id FROM products WHERE sku=%s", (product.sku,)
                                ).fetchone()[0]
                                legacy.execute(
                                    "INSERT INTO inventory (product_id, stock) VALUES (%s, %s)",
                                    (product_id, product.stock),
                                )

                    def seed_snapshot():
                        return subprocess.run(
                            [
                                sys.executable,
                                "-X",
                                "utf8",
                                "-B",
                                "infra/scripts/seed_catalog.py",
                                "--target",
                                target_name,
                                "--include-connectivity",
                                "--include-inventory",
                            ],
                            cwd=ROOT,
                            env=self.env,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            timeout=30,
                            check=False,
                        )

                    seeded = seed_snapshot()
                    self.assertEqual(seeded.returncode, 0, seeded.stderr)
                    self.assertIn("snapshot=catalog-small-v1", seeded.stdout)
                    with psycopg.connect(
                        self.env["DATABASE_URL_" + target], autocommit=True
                    ) as app_connection:
                        rows = snapshot(app_connection)
                        self.assertEqual(len(rows), 12)
                        self.assertCountEqual([row[0] for row in rows], skus)
                        for row in rows:
                            sku, *actual = row
                            self.assertEqual(tuple(actual), expected[sku], sku)
                        by_sku = {row[0]: row for row in rows}
                        self.assertEqual((by_sku["L05"][4], by_sku["L05"][5]), (True, 0))
                        self.assertEqual((by_sku["L07"][4], by_sku["L07"][5]), (False, 2))
                        self.assertEqual(
                            app_connection.execute(
                                "SELECT count(*), coalesce(sum(delta), 0) FROM stock_movements"
                            ).fetchone(),
                            (10, 29),
                        )
                        self.assertEqual(
                            app_connection.execute("SELECT count(*) FROM laptop_specs").fetchone()[0],
                            8,
                        )

                    repeated = seed_snapshot()
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    with psycopg.connect(
                        self.env["DATABASE_URL_" + target], autocommit=True
                    ) as app_connection:
                        self.assertEqual(snapshot(app_connection), rows)
                        # Remove only these two rows and their dependents in this disposable DB.
                        remove_fixture(target, ["L05", "L07"])
                        remaining = [row for row in rows if row[0] not in ("L05", "L07")]
                        self.assertEqual(snapshot(app_connection), remaining)
                        restored = seed_snapshot()
                        self.assertEqual(restored.returncode, 0, restored.stderr)
                        self.assertEqual(snapshot(app_connection), rows)
                finally:
                    remove_fixture(target, skus)

    def test_ops005_busy_port_and_recreate(self):
        self.compose("--profile", "check", "config", "--quiet")
        self.assertIn("PASS - app connected", self.compose("run", "--rm", "-T", "db-check"))
        self.assertIn("password authentication failed", self.compose(
            "run", "--rm", "--no-deps", "-T", "-e", "PGPASSWORD=wrong", "db-check", expected=2))
        first = self.compose("ps", "-q", "postgres").strip()
        old_url = self.env["DATABASE_MIGRATION_URL_TEST"]
        self.sql("TEST", "CREATE TABLE ops005_probe AS SELECT 531 AS value")
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            port = free_host_port()
            self.env["POSTGRES_PORT"] = str(busy.getsockname()[1])
            result = self.compose("up", "-d", "--wait", "--wait-timeout", "45",
                                  "--force-recreate", "postgres", expected=1)
            self.assertRegex(result, r"(?i)address already in use|port is already allocated|bind:|ports are not available")
            self.use_host_port(port)
            self.compose("up", "-d", "--wait", "--wait-timeout", "60", "--force-recreate", "postgres")
        self.assertNotEqual(first, self.compose("ps", "-q", "postgres").strip())
        self.assertEqual(self.compose("port", "postgres", "5432").strip(), f"127.0.0.1:{port}")
        self.assertEqual(self.sql("TEST", "SELECT value FROM ops005_probe"), 531)
        self.sql("TEST", "DROP TABLE ops005_probe")
        with self.assertRaisesRegex(RuntimeError, "POSTGRES_PORT"):
            self.migrate("TEST", command.current, DATABASE_MIGRATION_URL_TEST=old_url)
        for target in ("DEV", "TEST"):
            self.migrate(target, command.current)
            with psycopg.connect(self.env["DATABASE_URL_" + target], connect_timeout=5) as conn:
                identity = conn.execute("SELECT current_database(), current_user").fetchone()
                self.assertEqual(identity, (self.env["POSTGRES_DB_" + target], self.env["POSTGRES_APP_USER"]))
        self.assertIn("PASS - app connected", self.compose("run", "--rm", "-T", "db-check"))
        self.script("verify-migrations", HEAD)


if __name__ == "__main__":
    unittest.main(verbosity=2)
