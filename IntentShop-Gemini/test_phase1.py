"""Offline regressions for the Phase 1 plan, fixture and QA records."""
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import check
import check_split as split
import check_traceability as trace


class PhaseOne(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trace.PLAN.read_text(encoding="utf-8")
        cls.qa = trace.MATRIX.parent
        cls.design = cls.qa.parents[1] / "design"

    def test_accepted_cards_and_gate_records(self):
        with redirect_stdout(io.StringIO()):
            m01 = [row for row in check.plan_check() if row[3] == "M01"]
        expected = [f"INI-{i:03}" for i in range(1, 11)]
        expected += [f"{group}-{i:03}" for group in ("UX", "ARC") for i in range(1, 6)]
        expected += [f"INI-{i:03}" for i in range(11, 16)]
        self.assertEqual([row[0] for row in m01], expected)
        for code, _, status, _, _ in m01:
            with self.subTest(code=code):
                self.assertEqual(status, "DONE")
                file = "REVIEW-INI-001-010" if code in expected[:5] else code
                record = (self.qa / (file + ".md")).read_text(encoding="utf-8")
                self.assertIn(code, record)
                if file == code:
                    self.assertIn("DONE", record)
        for gate in ("NT-01", "G01"):
            status = check.gate_status(self.doc, gate)
            self.assertIn(status, {"REVIEW", "GO"})
            record = (self.qa / (gate + ".md")).read_text(encoding="utf-8")
            self.assertIn(f"**Trạng thái cổng** · {status} ·", record)

    def test_phase_two_handoff_matches_cards_gates_and_t01(self):
        folder = self.qa.parent / "S02"
        with redirect_stdout(io.StringIO()):
            cards = [row for row in check.plan_check() if row[3] == "M02"]
        groups = ("DB", "OPS", "BE", "UI", "QA")
        self.assertEqual([row[0] for row in cards], [f"{g}-{i:03}" for g in groups for i in range(1, 6)])
        nt = (folder / "NT-02.md").read_text(encoding="utf-8")
        for code, _, state, _, _ in cards:
            with self.subTest(code=code):
                self.assertEqual(state, "DONE")
                record = (folder / (code + ".md")).read_text(encoding="utf-8")
                self.assertIn(code, record)
                self.assertIn("DONE", record)
                self.assertIn(f"[{code}]({code}.md)", nt)
        for gate in ("NT-02", "G02"):
            status = check.gate_status(self.doc, gate)
            record = (folder / (gate + ".md")).read_text(encoding="utf-8")
            self.assertIn(f"**Trạng thái cổng** · {status} ·", record)
        if check.gate_status(self.doc, "G02") == "GO":
            self.assertEqual(check.gate_status(self.doc, "NT-02"), "GO")
        if check.gate_status(self.doc, "NT-02") == "GO":
            t01 = next(row for row in trace.rows(trace.CASES) if row["case_id"] == "T01")
            self.assertEqual(t01["status"], "PASS")

    def test_phase_three_handoff_matches_cards_gates_and_t02(self):
        folder = self.qa.parent / "S03"
        with redirect_stdout(io.StringIO()):
            cards = [row for row in check.plan_check() if row[3] == "M03"]
        groups = (("DB", 6, 10), ("BE", 6, 15), ("UI", 6, 10), ("INT", 1, 5))
        expected = [f"{g}-{i:03}" for g, start, end in groups for i in range(start, end + 1)]
        self.assertEqual([row[0] for row in cards], expected)
        review = (folder / "REVIEW-PHASE-03.md").read_text(encoding="utf-8")
        blocks = dict(re.findall(
            r"^#### ([A-Z]+-\d{3}) · (.*?)(?=^#{2,4} |\Z)", self.doc, re.M | re.S
        ))
        for code, _, state, _, _ in cards:
            with self.subTest(code=code):
                self.assertEqual(state, "DONE")
                self.assertIn(f"[{code}](../docs/qa/S03/{code}.md)", blocks[code])
                self.assertRegex(blocks[code], r"(?mi)^- \[x\] .*nghiệm thu")
                record = (folder / (code + ".md")).read_text(encoding="utf-8")
                self.assertIn(code, record)
                self.assertIn("DONE", record)
                self.assertIn(f"[{code}]({code}.md)", review)
        for gate in ("NT-03", "G03"):
            status = check.gate_status(self.doc, gate)
            self.assertEqual(status, "GO")
            record = (folder / (gate + ".md")).read_text(encoding="utf-8")
            self.assertIn(f"**Trạng thái cổng** · {status} ·", record)
        t02 = next(row for row in trace.rows(trace.CASES) if row["case_id"] == "T02")
        self.assertEqual(check.gate_status(self.doc, "G03"), "GO")
        self.assertEqual(check.gate_status(self.doc, "NT-03"), "GO")
        self.assertEqual(t02["status"], "PASS")
        self.assertIn('id="t02"', review)
        self.assertEqual(t02["evidence"], "docs/qa/S03/REVIEW-PHASE-03.md#t02")

    def test_case_cannot_point_to_missing_review(self):
        data = {p: trace.rows(p) for p in (trace.MATRIX, trace.CASES)}
        data[trace.CASES][0].update(status="PASS", actual="200/503/200", evidence="docs/missing-review.md")
        with patch.object(trace, "rows", side_effect=data.__getitem__):
            self.assertTrue(any("T01" in error for error in trace.check()))

    def test_gate_ignores_past_approval_and_dependencies(self):
        draft = "### G01 · S01\n\n**REVIEW** · Lần trước GO\n\n## M02\nG01 GO"
        self.assertEqual(check.gate_status(draft, "G01"), "REVIEW")
        self.assertEqual(check.gate_status(draft, "NT-01"), "TODO")

    def test_incomplete_checklist_is_rejected(self):
        for altered in (self.doc.replace("- [x]", "- [ ]", 1),
                        re.sub(r"^- \[x\] \*\*Hồi quy\*\*.*$", "", self.doc, count=1, flags=re.M)):
            with patch.object(Path, "read_text", return_value=altered), redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(SystemExit, "checklist"):
                    check.plan_check()

    def test_partial_coverage_is_not_a_pass(self):
        for statuses, expected in (
            ({"NOT RUN", "PASS"}, "NOT RUN"),
            ({"PASS", "N/A"}, "PASS"),
            ({"N/A"}, "N/A"),
            ({"BLOCKED", "NOT RUN"}, "BLOCKED"),
            ({"BLOCKED", "PASS", "FAIL"}, "FAIL"),
        ):
            self.assertEqual(trace.runtime_status(statuses), expected)

    def test_matrix_matches_ledger_and_markdown(self):
        self.assertEqual(trace.check(), [])
        md = (self.qa / "INI-014.md").read_text(encoding="utf-8")
        table = [line.strip("|").split("|") for line in md.splitlines() if re.match(r"^\| Q\d\d ", line)]
        matrix = trace.rows(trace.MATRIX)
        self.assertEqual(len(table), len(matrix))
        for cells, row in zip(table, matrix):
            code, name, modules, cases, refs, capture, status = (v.strip() for v in cells)
            self.assertEqual((code, name), (row["requirement_id"], row["requirement"]))
            self.assertEqual(modules.split(", "), row["module_ids"].split("|"))
            self.assertEqual(trace.expand_ids(cases, "T"), set(row["test_case_ids"].split("|")))
            links = [(self.qa / ref).resolve() for ref in re.findall(r"\]\(([^)]+)\)", refs)]
            self.assertEqual(links, [trace.ROOT / p for p in row["evidence_refs"].split("|")])
            self.assertEqual((capture, status), (row["evidence_to_capture"], row["runtime_status"]))

    def test_qa_tables_share_the_same_p0_cases(self):
        expected = {row["requirement_id"]: set(row["test_case_ids"].split("|"))
                    for row in trace.rows(trace.MATRIX)}
        for code in ("INI-011", "INI-012", "INI-013"):
            with self.subTest(code=code):
                doc = (self.qa / (code + ".md")).read_text(encoding="utf-8")
                pairs = re.findall(r"^\| (Q\d\d) · [^|]+\| ([^|]+) \|", doc, re.M)
                self.assertEqual(len(pairs), len(expected))
                self.assertEqual({q: trace.expand_ids(t, "T") for q, t in pairs}, expected)

    def test_bad_matrix_and_ledger_are_rejected(self):
        for path, index, field, bad in (
            (trace.MATRIX, 0, "test_case_ids", "T02"),
            (trace.MATRIX, 1, "module_ids", "M04"),
            (trace.MATRIX, 2, "evidence_refs", "|"),
            (trace.MATRIX, 3, "runtime_status", "PASS"),
            (trace.CASES, 1, "case_id", "T01"),
            (trace.CASES, 19, "expected", "Đã tạo đơn"),
            (trace.CASES, 2, "status", "PASS"),
            (trace.CASES, 0, "status", "N/A"),
            (trace.CASES, 0, "status", "BLOCKED"),
            (trace.CASES, 3, "actual", "Chưa chạy nhưng ghi kết quả"),
        ):
            with self.subTest(field=field, bad=bad):
                data = {p: trace.rows(p) for p in (trace.MATRIX, trace.CASES)}
                for case in data[trace.CASES]:
                    case.update(status="NOT RUN", actual="", evidence="")
                for row in data[trace.MATRIX]:
                    row["runtime_status"] = "NOT RUN"
                data[path][index][field] = bad
                with patch.object(trace, "rows", side_effect=data.__getitem__):
                    self.assertTrue(trace.check())

    def test_catalog_matches_appendix_c(self):
        products = check.rows("catalog.csv")
        actual = []
        for p in products:
            laptop = p["category"] == "laptop"
            actual.append([p["sku"], p["name"], f"{int(p['price_vnd']):,}".replace(",", "."),
                           p["stock"], {"1": "Có", "0": "Ẩn"}[p["active"]],
                           f"{p['ram_gb']} / {p['ssd_gb']}" if laptop else "—",
                           p["weight_g"] or "—", p["vram_gb"] or "—", p["ports"] or p["requires_port"]])
        expected = [[cell.strip() for cell in line.strip("|").split("|")]
                    for line in self.doc.splitlines() if re.match(r"^\| [LA]\d\d \|", line)]
        self.assertCountEqual(actual, expected)

    def test_erd_relations_match_foreign_keys(self):
        erd = (self.design / "ARC-002.md").read_text(encoding="utf-8")
        tables = re.findall(r"^    (\w+) \{\n(.*?)^    \}", erd, re.M | re.S)
        actual = {name: body for name, body in tables if not name.endswith("_ref")}
        self.assertEqual(len(actual), 21)
        self.assertIn("string email_normalized UK", actual["users"])
        self.assertRegex(self.doc, r"(?m)^\| Danh tính \|.*\bemail_normalized\b")
        keys = {(name, column) for name, body in actual.items()
                for column in re.findall(r"^ +uuid (\w+) .*?\bFK\b", body, re.M)}
        matrix = re.findall(r"^\| `(\w+)\.(\w+) → (\w+)\.id`", erd, re.M)
        self.assertEqual(len(matrix), 27)
        self.assertCountEqual(keys, [(child, column) for child, column, _ in matrix])
        edges = [(parent.removesuffix("_ref"), child.removesuffix("_ref"))
                 for parent, child in re.findall(r"^    (\w+) \S+--\S+ (\w+) :", erd, re.M)]
        expected = [(parent, child) for child, _, parent in matrix]
        # This relationship is drawn on both the inventory and order slides.
        self.assertCountEqual(edges, expected + [("order_items", "stock_movements")])
        for parent, child in edges:
            self.assertIn(parent, actual)
            self.assertIn(child, actual)

    def test_db001_dev_test_configuration_is_separate_and_local(self):
        config = (trace.ROOT / "infra" / "compose.yaml").read_text(encoding="utf-8")
        example = (trace.ROOT / "infra" / ".env.example").read_text(encoding="utf-8")
        init = (trace.ROOT / "infra" / "scripts" / "10-create-test-database.sh").read_text(encoding="utf-8")
        verify = (trace.ROOT / "infra" / "scripts" / "verify-databases.sh").read_text(encoding="utf-8")
        reset = (trace.ROOT / "infra" / "scripts" / "reset-test-database.sh").read_text(encoding="utf-8")
        variables = dict(re.findall(r"^(\w+)=([^#\n]*)$", example, re.M))
        self.assertNotEqual(variables["POSTGRES_DB_DEV"], variables["POSTGRES_DB_TEST"])
        self.assertIn(variables["POSTGRES_DB_DEV"], variables["DATABASE_URL_DEV"])
        self.assertIn(variables["POSTGRES_DB_TEST"], variables["DATABASE_URL_TEST"])
        self.assertIn("127.0.0.1:", config)
        self.assertIn("postgres:17.12-alpine", config)
        self.assertIn("postgres_data:/var/lib/postgresql/data", config)
        common = (trace.ROOT / "infra" / "scripts" / "postgres-common.bash").read_text(encoding="utf-8")
        self.assertIn('[[ "$database_dev" == "$database_test" ]]', common)
        self.assertIn("intentshop.test_database", init)
        self.assertIn("alembic_version", verify)
        self.assertIn('dropdb --if-exists --force', reset)
        self.assertLess(reset.index("require_test_target"), reset.index("dropdb"))
        self.assertIn("20-configure-roles.sh --test-only", reset)
        self.assertIn("pg_isready -h 127.0.0.1", config)
        for script in (trace.ROOT / "infra" / "scripts").glob("*.*sh"):
            self.assertNotIn(b"\r", script.read_bytes(), script.name)
        self.assertNotIn("docker compose down -v", (trace.ROOT / "infra" / "README.md").read_text(encoding="utf-8"))

    def test_db002_roles_keep_application_away_from_schema_ddl(self):
        env = (trace.ROOT / "infra" / ".env.example").read_text(encoding="utf-8")
        compose = (trace.ROOT / "infra" / "compose.yaml").read_text(encoding="utf-8")
        configure = (trace.ROOT / "infra" / "scripts" / "20-configure-roles.sh").read_text(encoding="utf-8")
        verify = (trace.ROOT / "infra" / "scripts" / "verify-roles.sh").read_text(encoding="utf-8")
        values = dict(re.findall(r"^(\w+)=([^#\n]*)$", env, re.M))
        self.assertEqual(values["POSTGRES_APP_USER"], "intentshop_app")
        self.assertEqual(values["POSTGRES_MIGRATION_USER"], "intentshop_migrator")
        self.assertNotIn(values["POSTGRES_USER"], (values["POSTGRES_APP_USER"], values["POSTGRES_MIGRATION_USER"]))
        self.assertNotEqual(values["POSTGRES_APP_USER"], values["POSTGRES_MIGRATION_USER"])
        for env_name in ("POSTGRES_APP_USER", "POSTGRES_APP_PASSWORD",
                         "POSTGRES_MIGRATION_USER", "POSTGRES_MIGRATION_PASSWORD"):
            self.assertIn(env_name, compose)
        self.assertIn("/docker-entrypoint-initdb.d/20-configure-roles.sh", compose)
        self.assertIn("NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT", configure)
        self.assertIn("REVOKE CONNECT ON DATABASE postgres FROM PUBLIC", configure)
        self.assertIn('REVOKE CONNECT, CREATE, TEMP ON DATABASE :"database_name"', configure)
        self.assertIn('FROM PUBLIC, :"app_role", :"migration_role"', configure)
        self.assertIn("REVOKE ALL ON SCHEMA public FROM PUBLIC", configure)
        self.assertIn("GRANT USAGE, CREATE ON SCHEMA public TO :\"migration_role\"", configure)
        self.assertIn("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :\"app_role\"", configure)
        common = (trace.ROOT / "infra" / "scripts" / "postgres-common.bash").read_text(encoding="utf-8")
        self.assertIn("PGREQUIREAUTH=scram-sha-256", common)
        self.assertIn("GRANT USAGE ON SEQUENCES", configure)
        self.assertNotIn("DROP TABLE IF EXISTS", verify)
        for operation in ("CREATE TABLE", "CREATE SCHEMA", "CREATE TEMP TABLE", "ALTER TABLE",
                          "DROP TABLE", "TRUNCATE", "SELECT setval"):
            self.assertIn(f'expect_denied "{operation}', verify)
        self.assertIn("42501", verify)

    def test_db003_alembic_baseline_is_repeatable_and_role_scoped(self):
        project = trace.ROOT / "IntentShop-Gemini"
        config = (project / "alembic.ini").read_text(encoding="utf-8")
        environment = (project / "migrations" / "env.py").read_text(encoding="utf-8")
        baseline = (project / "migrations" / "versions" / "0001_schema_baseline.py").read_text(encoding="utf-8")
        requirements = (project / "requirements.txt").read_text(encoding="utf-8")
        verifier = (trace.ROOT / "infra" / "scripts" / "verify-migrations.sh").read_text(encoding="utf-8")
        self.assertIn("script_location = %(here)s/migrations", config)
        guide = (trace.ROOT / "infra" / "README.md").read_text(encoding="utf-8")
        self.assertIn("-x target=dev", guide)
        for heading in ("Quyền và migration", "Tạo lại DB test"):
            section = guide.split("## " + heading, 1)[1].split("\n## ", 1)[0]
            self.assertIn("-x target=test current --check-heads", section)
            self.assertRegex(section, r"(?m)/verify-migrations\.sh$")
        self.assertIn("resolve_migration_url(settings, target)", environment)
        database = (trace.ROOT / "apps/api/app/database.py").read_text(encoding="utf-8")
        self.assertIn("DATABASE_MIGRATION_URL", database)
        self.assertIn("on_version_apply=protect_version_table", environment)
        self.assertIn("version_table_schema=\"public\"", environment)
        self.assertIn("REVOKE ALL PRIVILEGES ON TABLE public.alembic_version", environment)
        self.assertIn("target_metadata = Base.metadata", environment)
        self.assertIn("from app.models import Base", environment)
        self.assertIn('type_ == "table" and name == "alembic_version"', environment)
        self.assertIn('revision: str = "db003_baseline"', baseline)
        self.assertIn("down_revision: Union[str, None] = None", baseline)
        self.assertNotIn("op.create_table", baseline)
        self.assertNotIn("op.drop_table", baseline)
        for package in ("SQLAlchemy==", "alembic==", "psycopg[binary]=="):
            self.assertIn(package, requirements)
        self.assertIn("has_table_privilege", verifier)
        self.assertIn("current_user", verifier)

    def test_db006_user_email_is_normalized_and_unique_in_database(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0002_users.py").read_text(encoding="utf-8")
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(encoding="utf-8")
        self.assertIn('revision: str = "db006_users"', migration)
        self.assertIn('down_revision: Union[str, None] = "db003_baseline"', migration)
        self.assertIn('sa.Computed("lower(email)", persisted=True)', migration)
        self.assertIn('op.create_index("uq_users_email_normalized", "users", ["email_normalized"], unique=True)', migration)
        self.assertIn('Computed("lower(email)", persisted=True)', model)
        self.assertIn('Index("uq_users_email_normalized", "email_normalized", unique=True)', model)
        self.assertIn("test_db006_users_normalize_email_and_preserve_account_state", runtime)

    def test_db007_user_roles_are_constrained_in_model_and_migration(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0003_user_roles.py").read_text(encoding="utf-8")
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(encoding="utf-8")
        self.assertIn('revision: str = "db007_user_roles"', migration)
        self.assertIn('down_revision: Union[str, None] = "db006_users"', migration)
        self.assertIn('"ck_users_role_allowed", "users", "role IN (\'buyer\', \'admin\')"', migration)
        self.assertIn('CheckConstraint("role IN (\'buyer\', \'admin\')", name="ck_users_role_allowed")', model)
        self.assertIn("test_db007_roles_are_constrained_and_existing_users_default_to_buyer", runtime)

    def test_db008_sessions_reference_users_and_track_expiry(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0004_sessions.py").read_text(encoding="utf-8")
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(encoding="utf-8")
        self.assertIn('revision: str = "db008_sessions"', migration)
        self.assertIn('down_revision: Union[str, None] = "db007_user_roles"', migration)
        self.assertIn("sa.ForeignKeyConstraint(", migration)
        self.assertIn('["user_id"], ["users.id"]', migration)
        self.assertIn('"expires_at", sa.DateTime(timezone=True), nullable=False', migration)
        self.assertIn("class UserSession(Base):", model)
        self.assertIn('ForeignKey("users.id", name="fk_sessions_user_id_users")', model)
        self.assertIn("test_db008_sessions_require_a_user_and_expire_without_changing_users", runtime)

    def test_db009_sessions_have_revocation_and_active_lookup_index(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0005_session_revocation.py").read_text(encoding="utf-8")
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(encoding="utf-8")
        self.assertIn('revision: str = "db009_session_revocation"', migration)
        self.assertIn('down_revision: Union[str, None] = "db008_sessions"', migration)
        self.assertIn('"revoked_at", sa.DateTime(timezone=True), nullable=True', migration)
        self.assertIn('"ix_sessions_active_user_expiry"', migration)
        self.assertIn('postgresql_where=sa.text("revoked_at IS NULL")', migration)
        self.assertIn('postgresql_where=text("revoked_at IS NULL")', model)
        self.assertIn("test_db009_revocation_removes_active_sessions_and_index_is_valid", runtime)

    def test_db010_identity_seed_is_repeatable_and_fails_closed_on_role_conflicts(self):
        seed = (trace.ROOT / "infra" / "scripts" / "seed-identities.sh").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(encoding="utf-8")
        self.assertIn("buyer-a@intentshop.invalid", seed)
        self.assertIn("buyer-b@intentshop.invalid", seed)
        self.assertIn("admin@intentshop.invalid", seed)
        self.assertIn("ON CONFLICT (email_normalized) DO NOTHING", seed)
        self.assertIn("role conflict or incomplete fixture", seed)
        self.assertIn("test_db010_identity_seed_is_idempotent_and_preserves_roles_and_sessions", runtime)

    def test_db011_categories_have_a_unique_revision_and_postgres_regression(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0007_categories.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(encoding="utf-8")
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-011.md").read_text(
            encoding="utf-8"
        )
        self.assertIn('revision: str = "db011_categories"', migration)
        self.assertIn('down_revision: Union[str, None] = "db010_user_password_hash"', migration)
        self.assertIn('"categories"', migration)
        self.assertNotIn('"products"', migration)
        self.assertIn('sa.UniqueConstraint("code", name="uq_categories_code")', migration)
        self.assertIn("class Category(Base):", model)
        self.assertIn('UniqueConstraint("code", name="uq_categories_code")', model)
        self.assertIn(
            "test_db011_categories_require_unique_codes_and_preserve_accounts", runtime
        )
        self.assertIn("uq_categories_code", evidence)
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-011", evidence)

    def test_db012_products_link_categories_and_reject_duplicate_skus(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0008_products.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(encoding="utf-8")
        self.assertIn('revision: str = "db012_products"', migration)
        self.assertIn('down_revision: Union[str, None] = "db011_categories"', migration)
        self.assertIn('sa.UniqueConstraint("sku", name="uq_products_sku")', migration)
        self.assertIn('["categories.id"]', migration)
        self.assertIn("class Product(Base):", model)
        self.assertIn('UniqueConstraint("sku", name="uq_products_sku")', model)
        self.assertIn('ForeignKey("categories.id", name="fk_products_category_id_categories")', model)
        self.assertIn("test_db012_products_require_category_and_unique_sku", runtime)

    def test_db013_price_and_active_constraints_keep_zero_price_unpublished(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (
            project / "migrations" / "versions" / "0009_product_price_active.py"
        ).read_text(encoding="utf-8")
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-013.md").read_text(
            encoding="utf-8"
        )
        self.assertIn('revision: str = "db013_product_price_active"', migration)
        self.assertIn('down_revision: Union[str, None] = "db012_products"', migration)
        self.assertIn('sa.Column("price_vnd", sa.BigInteger()', migration)
        self.assertIn('sa.Column("active", sa.Boolean()', migration)
        self.assertIn('"ck_products_price_vnd_nonnegative"', migration)
        self.assertIn('"ck_products_active_requires_positive_price"', migration)
        self.assertIn("price_vnd: Mapped[int]", model)
        self.assertIn("active: Mapped[bool]", model)
        self.assertIn("test_db013_products_reject_negative_prices_and_block_zero_price_sales", runtime)
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-013", evidence)

    def test_db014_products_use_optimistic_versions_and_update_timestamps(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0010_product_versioning.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-014.md").read_text(
            encoding="utf-8"
        )
        self.assertIn('revision: str = "db014_product_versioning"', migration)
        self.assertIn('down_revision: Union[str, None] = "db013_product_price_active"', migration)
        self.assertIn('sa.Column("version", sa.Integer()', migration)
        self.assertIn('sa.Column("updated_at", sa.DateTime(timezone=True)', migration)
        self.assertIn('CheckConstraint("version >= 1", name="ck_products_version_positive")', model)
        self.assertIn('onupdate=func.statement_timestamp()', model)
        self.assertIn('__mapper_args__ = {"version_id_col": version}', model)
        self.assertIn("test_db014_product_version_increments_once_and_rejects_stale_updates", runtime)
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-014", evidence)

    def test_db015_catalog_seed_keeps_source_and_synthetic_label_separate(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0011_product_provenance.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(encoding="utf-8")
        seed = (trace.ROOT / "infra" / "scripts" / "seed_catalog.py").read_text(encoding="utf-8")
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-015.md").read_text(
            encoding="utf-8"
        )
        catalog = trace.rows(trace.ROOT / "IntentShop-Gemini" / "catalog.csv")
        self.assertIn('revision: str = "db015_product_provenance"', migration)
        self.assertIn('down_revision: Union[str, None] = "db014_product_versioning"', migration)
        self.assertIn('"source",', migration)
        self.assertIn('sa.Column("is_synthetic", sa.Boolean()', migration)
        self.assertIn("source: Mapped[str]", model)
        self.assertIn("is_synthetic: Mapped[bool]", model)
        self.assertIn('row.get("source") != "synthetic"', seed)
        self.assertIn('SOURCE_PROVENANCE = "V3 Appendix C"', seed)
        self.assertIn("ON CONFLICT (sku) DO NOTHING", seed)
        self.assertIn("test_db015_seed_catalog_is_idempotent_and_keeps_synthetic_provenance", runtime)
        self.assertEqual(len(catalog), 12)
        self.assertTrue(all(row["source"] == "synthetic" for row in catalog))
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-015", evidence)

    def test_db016_laptop_specs_are_optional_one_to_one_product_rows(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0012_laptop_specs.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(
            encoding="utf-8"
        )
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-016.md").read_text(
            encoding="utf-8"
        )
        self.assertIn('revision: str = "db016_laptop_specs"', migration)
        self.assertIn('down_revision: Union[str, None] = "db015_product_provenance"', migration)
        self.assertIn('"laptop_specs"', migration)
        self.assertIn('sa.PrimaryKeyConstraint("product_id", name="pk_laptop_specs")', migration)
        self.assertIn(
            'name="fk_laptop_specs_product_id_products"', migration
        )
        self.assertIn('class LaptopSpec(Base):', model)
        self.assertIn('ForeignKey("products.id", name="fk_laptop_specs_product_id_products")', model)
        self.assertIn("test_db016_laptop_specs_are_one_to_one_and_keep_catalog_skus", runtime)
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-016", evidence)

    def test_db017_laptop_spec_values_keep_unknowns_null(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0013_laptop_spec_values.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(
            encoding="utf-8"
        )
        seed = (trace.ROOT / "infra" / "scripts" / "seed_catalog.py").read_text(
            encoding="utf-8"
        )
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-017.md").read_text(
            encoding="utf-8"
        )
        catalog = trace.rows(project / "catalog.csv")
        l08 = next(row for row in catalog if row["sku"] == "L08")
        self.assertEqual(l08["weight_g"], "")
        self.assertIn('revision: str = "db017_laptop_spec_values"', migration)
        self.assertIn('down_revision: Union[str, None] = "db016_laptop_specs"', migration)
        for field in ("ram_gb", "ssd_gb", "gpu_type", "weight_g", "vram_gb"):
            self.assertIn(f'"{field}"', migration)
            self.assertIn(f"{field}: Mapped[", model)
            self.assertIn(f'"{field}"', seed)
        self.assertIn('"ck_laptop_specs_weight_positive_when_known"', migration)
        self.assertIn("def seed_laptop_specs(", seed)
        self.assertIn('"--include-laptop-specs"', seed)
        self.assertIn("test_db017_laptop_spec_values_preserve_unknowns_and_catalog_source", runtime)
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-017", evidence)

    def test_db018_connectivity_uses_declared_port_values(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0014_explicit_port_compatibility.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(
            encoding="utf-8"
        )
        seed = (trace.ROOT / "infra" / "scripts" / "seed_catalog.py").read_text(
            encoding="utf-8"
        )
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        architecture = (trace.ROOT / "docs" / "design" / "ARC-002.md").read_text(
            encoding="utf-8"
        )
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-018.md").read_text(
            encoding="utf-8"
        )
        catalog = trace.rows(project / "catalog.csv")
        a01 = next(row for row in catalog if row["sku"] == "A01")
        self.assertEqual(a01["requires_port"], "USB-A")
        self.assertIn('revision: str = "db018_explicit_ports"', migration)
        self.assertIn('down_revision: Union[str, None] = "db017_laptop_spec_values"', migration)
        self.assertIn('"requires_port"', migration)
        self.assertIn('"ports"', migration)
        self.assertIn('"ck_products_requires_port"', migration)
        self.assertIn('requires_port: Mapped[str | None]', model)
        self.assertIn('ports: Mapped[list[str] | None]', model)
        self.assertIn("def seed_connectivity(", seed)
        self.assertIn('"--include-connectivity"', seed)
        self.assertIn("test_db018_ports_match_source_without_name_inference", runtime)
        self.assertIn("Không suy diễn cổng từ tên sản phẩm.", architecture)
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-018", evidence)

    def test_db019_inventory_is_product_keyed_and_nonnegative(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0015_inventory.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(
            encoding="utf-8"
        )
        seed = (trace.ROOT / "infra" / "scripts" / "seed_catalog.py").read_text(
            encoding="utf-8"
        )
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-019.md").read_text(
            encoding="utf-8"
        )
        self.assertIn('revision: str = "db019_product_inventory"', migration)
        self.assertIn('down_revision: Union[str, None] = "db018_explicit_ports"', migration)
        self.assertIn('"inventory"', migration)
        self.assertIn('"fk_inventory_product_id_products"', migration)
        self.assertIn('"ck_inventory_stock_nonnegative"', migration)
        self.assertIn('"ck_inventory_version_positive"', migration)
        self.assertIn('class Inventory(Base):', model)
        self.assertIn('ForeignKey("products.id", name="fk_inventory_product_id_products")', model)
        self.assertIn('CheckConstraint("stock >= 0", name="ck_inventory_stock_nonnegative")', model)
        self.assertIn('"version_id_col": version', model)
        self.assertIn("def seed_inventory(", seed)
        self.assertIn('"--include-inventory"', seed)
        self.assertIn("test_db019_inventory_is_one_to_one_nonnegative_and_matches_catalog", runtime)
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-019", evidence)
        self.assertIn("Ràng buộc ghi trực tiếp", evidence)

    def test_db020_stock_movement_ledger_is_idempotent_and_reasoned(self):
        project = trace.ROOT / "IntentShop-Gemini"
        migration = (project / "migrations" / "versions" / "0016_stock_movements.py").read_text(
            encoding="utf-8"
        )
        model = (trace.ROOT / "apps" / "api" / "app" / "models.py").read_text(
            encoding="utf-8"
        )
        service = (trace.ROOT / "apps" / "api" / "app" / "stock_movements.py").read_text(
            encoding="utf-8"
        )
        runtime = (trace.ROOT / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (trace.ROOT / "docs" / "qa" / "S04" / "DB-020.md").read_text(
            encoding="utf-8"
        )
        self.assertIn('revision: str = "db020_stock_movements"', migration)
        self.assertIn('down_revision: Union[str, None] = "db019_product_inventory"', migration)
        for name in (
            "uq_stock_movements_operation_key",
            "uq_stock_movements_order_item_type",
            "ck_stock_movements_delta_nonzero",
            "ck_stock_movements_reason_nonblank",
        ):
            self.assertIn(name, migration)
            self.assertIn(name, model)
        self.assertIn("class StockMovement(Base):", model)
        self.assertIn("def record_stock_movement(", service)
        self.assertIn("on_conflict_do_nothing", service)
        self.assertIn("StockMovementKeyReuseError", service)
        self.assertIn("test_db020_stock_movements_are_reasoned_and_idempotent", runtime)
        self.assertIn("**DONE**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-020", evidence)

    def test_db016_to_db025_acceptance_matches_workspace_plan(self):
        blocks = dict(re.findall(
            r"^#### (DB-\d{3}) · (.*?)(?=^#{2,4} |\Z)", self.doc, re.M | re.S
        ))
        for number in range(16, 26):
            code = f"DB-{number:03}"
            with self.subTest(code=code):
                block = blocks[code]
                self.assertIn("**DONE** · M04", block)
                self.assertIn(f"DB-{number - 1:03} DONE", block)
                self.assertIn(f"[{code}](../docs/qa/S04/{code}.md)", block)
                self.assertIn("- [x] **Đạt khi**", block)
                self.assertIn("- [x] **Hồi quy**", block)
                self.assertRegex(block, rf"(?mi)^- \[x\] .*nghiệm thu {code}\b")
                record = (self.qa.parent / "S04" / f"{code}.md").read_text(encoding="utf-8")
                self.assertIn(f"**DONE** · Người dùng nghiệm thu {code}", record)
                self.assertIn(f"☑ Người dùng đã xác nhận {code} · PASS", record)
        review = (self.qa.parent / "S04" / "REVIEW-DB-021-025.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("**Đã nghiệm thu bản sửa** · Người dùng · 2027-01-02", review)
        self.assertIn("☑ Người dùng đã nghiệm thu bản sửa DB-021–DB-025 · PASS", review)
        self.assertIn("Rà soát liên thẻ** · DONE · Người dùng đã nghiệm thu bản sửa", self.doc)

    def test_db022_import_units_row_context_and_foreign_keys_are_traced(self):
        root = trace.ROOT
        seed = (root / "infra" / "scripts" / "seed_catalog.py").read_text(encoding="utf-8")
        offline = (root / "infra" / "tests" / "test_seed_catalog.py").read_text(
            encoding="utf-8"
        )
        runtime = (root / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (root / "docs" / "qa" / "S04" / "DB-022.md").read_text(
            encoding="utf-8"
        )
        block = self.doc.split("#### DB-022", 1)[1].split("#### DB-023", 1)[0]
        for marker in (
            "def row_error(",
            "CATEGORY_CODES",
            "price_vnd must be a whole-number amount of VND",
            'unit = "grams" if field == "weight_g" else "GB"',
            "line_number=line",
        ):
            self.assertIn(marker, seed)
        self.assertIn("test_invalid_units_and_category_reference_report_row_and_reason", offline)
        self.assertIn("test_db022_foreign_keys_reject_unmatched_import_references", runtime)
        for foreign_key in (
            "fk_products_category_id_categories",
            "fk_laptop_specs_product_id_products",
            "fk_inventory_product_id_products",
        ):
            self.assertIn(foreign_key, evidence)
        self.assertIn("**DONE**", block)
        self.assertIn("[x] **Đạt khi**", block)
        self.assertIn("[x] **Hồi quy**", block)
        self.assertIn("[x] Người dùng nghiệm thu DB-022 ngày 2027-01-02.", block)
        self.assertIn("docs/qa/S04/DB-022.md", self.doc)

    def test_db023_late_seed_failure_rolls_back_and_is_accepted(self):
        root = trace.ROOT
        runtime = (root / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (root / "docs" / "qa" / "S04" / "DB-023.md").read_text(
            encoding="utf-8"
        )
        block = self.doc.split("#### DB-023", 1)[1].split("#### DB-024", 1)[0]
        self.assertIn("test_db023_seed_catalog_rolls_back_after_last_inventory_failure", runtime)
        self.assertIn("DB-023 injected late failure", runtime)
        self.assertIn("**1/1 PASS**", evidence)
        self.assertIn("☑ Người dùng đã xác nhận DB-023", evidence)
        self.assertIn("**DONE** · M04", block)
        self.assertIn("[x] **Đạt khi**", block)
        self.assertIn("[x] **Hồi quy**", block)
        self.assertIn("[x] Người dùng nghiệm thu DB-023 ngày 2027-01-02.", block)

    def test_db024_opening_movement_is_idempotent_and_reconciled(self):
        root = trace.ROOT
        seed = (root / "infra" / "scripts" / "seed_catalog.py").read_text(encoding="utf-8")
        runtime = (root / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (root / "docs" / "qa" / "S04" / "DB-024.md").read_text(
            encoding="utf-8"
        )
        block = self.doc.split("#### DB-024", 1)[1].split("#### DB-025", 1)[0]
        for marker in (
            "OPENING_MOVEMENT_TYPE = \"opening\"",
            "opening:catalog-v3:{product.sku}",
            "Existing inventory for SKU",
            "does not reconcile with its movement ledger",
        ):
            self.assertIn(marker, seed)
        self.assertIn("test_db024_opening_movements_are_idempotent_for_initial_inventory", runtime)
        self.assertIn("1/1 PASS", evidence)
        self.assertIn("**DONE**", block)
        self.assertIn("[x] **Đạt khi**", block)
        self.assertIn("[x] **Hồi quy**", block)
        self.assertIn("[x] Người dùng nghiệm thu DB-024 ngày 2027-01-02.", block)

    def test_db025_freezes_sample_snapshot_and_edge_states(self):
        root = trace.ROOT
        manifest_path = root / "IntentShop-Gemini" / "catalog-snapshot.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        seed = (root / "infra" / "scripts" / "seed_catalog.py").read_text(encoding="utf-8")
        runtime = (root / "infra" / "tests" / "check_postgres.py").read_text(
            encoding="utf-8"
        )
        evidence = (root / "docs" / "qa" / "S04" / "DB-025.md").read_text(
            encoding="utf-8"
        )
        block = self.doc.split("#### DB-025", 1)[1].split("#### BE-016", 1)[0]
        self.assertEqual(manifest["snapshot_id"], "catalog-small-v1")
        self.assertEqual(manifest["edge_states"], {
            "L05": {"stock": 0, "active": True},
            "L07": {"stock": 2, "active": False},
        })
        for record in (block, evidence):
            self.assertIn(manifest["snapshot_id"], record)
            self.assertIn(manifest["sha256"], record)
        self.assertIn("verify_catalog_snapshot", seed)
        self.assertIn("SHA-256 mismatch; refusing to seed", seed)
        self.assertIn("test_db025_frozen_catalog_restores_exact_states_and_specs", runtime)
        self.assertIn("**DONE** · M04", block)
        self.assertIn("[x] **Đạt khi**", block)
        self.assertIn("[x] **Hồi quy**", block)
        self.assertIn("[x] Người dùng nghiệm thu DB-025 ngày 2027-01-02.", block)
        self.assertIn("☑ Người dùng đã xác nhận DB-025", evidence)

    def test_db004_vector_preflight_reports_missing_extension_before_indexing(self):
        probe = (trace.ROOT / "infra" / "scripts" / "verify-vector-support.sh").read_text(encoding="utf-8")
        self.assertIn("pg_available_extensions", probe)
        self.assertIn("pg_extension", probe)
        self.assertIn("pgvector files are unavailable", probe)
        self.assertIn("<->", probe)
        self.assertIn("no vector index was attempted", probe)
        self.assertIn("exit 2", probe)
        self.assertNotRegex(probe, r"(?i)CREATE\s+(?:UNIQUE\s+)?INDEX")

    def test_db005_backup_restore_uses_a_separate_database_and_cleans_up(self):
        rehearsal = (trace.ROOT / "infra" / "scripts" / "backup-restore-test.sh").read_text(encoding="utf-8")
        guide = (trace.ROOT / "infra" / "README.md").read_text(encoding="utf-8")
        self.assertIn("pg_dump --format=custom", rehearsal)
        self.assertIn("pg_restore --exit-on-error", rehearsal)
        self.assertIn('restore_database="db005_restore_', rehearsal)
        self.assertIn("source_oid_after", rehearsal)
        self.assertIn("source_data_after", rehearsal)
        self.assertIn("default_transaction_read_only=on", rehearsal)
        self.assertNotRegex(rehearsal, r"(?i)(?:CREATE|DROP)\s+TABLE")
        self.assertNotIn("--no-acl", rehearsal)
        self.assertIn("dropdb --if-exists --force", rehearsal)
        self.assertIn("backup-restore-test.sh", guide)
        self.assertNotIn("docker compose down -v", guide)

    def test_arc_intent_and_sources(self):
        spec = (self.design / "ARC-003.md").read_text(encoding="utf-8")
        example = json.loads(spec.split("```json", 1)[1].split("```", 1)[0])
        appendix = self.doc.split("## Phụ lục B ·", 1)[1]
        self.assertEqual(example, json.loads(appendix.split("~~~json", 1)[1].split("~~~", 1)[0]))
        turns = dict(re.findall(r"^\| ([1-5]) \| (?:Khách|Trợ lý) \| “(.+)” \|", self.doc, re.M))
        self.assertEqual(len(turns), 5)
        design = dict(re.findall(r"^\| ([1-5]) \| (?:Người mua|Trợ lý) \| (.+) \|", spec, re.M))
        self.assertEqual(turns, design)
        script = (self.qa / "INI-015.md").read_text(encoding="utf-8")
        dialogue = re.findall(r"^\| A([0-4]) [^|]+\| “(.+)” \|", script, re.M)
        self.assertEqual(turns, {str(int(n) + 1): text for n, text in dialogue})
        for field in [example["budget"], *example["hard"], *example["required_accessories"]]:
            self.assertIn(field["source_turn"], (1, 3, 5))
            self.assertIn(field["source_excerpt"], turns[str(field["source_turn"])])

    def test_arc_routes_match_appendix_a(self):
        spec = (self.design / "ARC-004.md").read_text(encoding="utf-8")
        appendix = self.doc.split("### API dưới tiền tố", 1)[1].split("### Trạng thái", 1)[0]
        def routes(section):
            return set(re.findall(r"(?:GET|POST|PATCH|DELETE|PUT) /[\w/{}-]+", section))
        self.assertIn("GET /admin/access-check", routes(appendix))
        self.assertEqual(routes(appendix), routes(spec.split("## Demo OpenAPI", 1)[0]))

    def test_split_invalid_inputs(self):
        draft = [{"family_id": f"{g}-{i}", "group_id": g} for g in split.GROUPS for i in range(10)]
        manifest = split.assign(draft, "fixed")
        queries = [dict(query_id=f"q{i}", family_id=r["family_id"], variant="canonical", text=f"Mẫu {i}")
                   for i, r in enumerate(manifest)]
        self.assertEqual(split.validate(manifest, queries, "fixed"), [])
        self.assertTrue(split.validate(manifest, queries, ""))
        for change in ({"text": None}, {"split": "test"}, {"variant": ""}, {"query_id": "q1"}):
            rows = [queries[0] | change, *queries[1:]]
            self.assertTrue(split.validate(manifest, rows, "fixed"))
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "input.csv"
            for contents in ("id,id\n1,1", "id,name\n1", "id\n1,extra"):
                source.write_text(contents, encoding="utf-8")
                with self.assertRaises(ValueError):
                    split.read_csv(source, {"id"})
