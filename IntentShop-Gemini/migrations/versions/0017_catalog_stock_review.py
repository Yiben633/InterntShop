"""Enforce the catalog and stock invariants reviewed after DB-020."""

from alembic import op

revision = "db016_020_catalog_stock_review"
down_revision = "db020_stock_movements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_laptop_specs_gpu_vram",
        "laptop_specs",
        "gpu_type IS NULL OR vram_gb IS NULL OR "
        "(gpu_type = 'integrated' AND vram_gb = 0) OR "
        "(gpu_type = 'discrete' AND vram_gb > 0)",
    )
    op.create_check_constraint(
        "ck_laptop_specs_port_codes",
        "laptop_specs",
        """ports IS NULL OR CAST(ports AS jsonb) IN (
            '[]', '["USB-A"]', '["USB-C"]', '["USB-A","USB-C"]', '["USB-C","USB-A"]'
        )""",
    )
    op.create_check_constraint(
        "ck_stock_movements_text",
        "stock_movements",
        r"reason ~ '\S' AND movement_type !~ '^\s|\s$' AND operation_key !~ '^\s|\s$'",
    )

    # Check both sides of each relationship. Lock parents against a concurrent
    # reclassification until the child write commits. Missing parents use the FK.
    op.execute("""
        CREATE FUNCTION public.check_catalog_kind() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE kind text;
        BEGIN
            IF TG_TABLE_NAME = 'laptop_specs' THEN
                SELECT c.code INTO kind FROM public.products p
                JOIN public.categories c ON c.id = p.category_id
                WHERE p.id = NEW.product_id FOR SHARE OF p, c;
                IF kind <> 'laptop' THEN
                    RAISE EXCEPTION 'Only laptops can have laptop specifications'
                        USING ERRCODE = '23514';
                END IF;
            ELSIF TG_TABLE_NAME = 'products' THEN
                SELECT code INTO kind FROM public.categories
                WHERE id = NEW.category_id FOR SHARE;
                IF (kind = 'laptop' AND NEW.requires_port IS NOT NULL)
                   OR (kind <> 'laptop' AND EXISTS (
                        SELECT FROM public.laptop_specs WHERE product_id = NEW.id
                   )) THEN
                    RAISE EXCEPTION 'Product details conflict with its category'
                        USING ERRCODE = '23514';
                END IF;
            ELSIF EXISTS (
                SELECT FROM public.products p
                LEFT JOIN public.laptop_specs s ON s.product_id = p.id
                WHERE p.category_id = NEW.id AND (
                    (NEW.code = 'laptop' AND p.requires_port IS NOT NULL)
                    OR (NEW.code <> 'laptop' AND s.product_id IS NOT NULL)
                )
            ) THEN
                RAISE EXCEPTION 'Category change conflicts with product details'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END
        $$
    """)
    for table, event in (
        ("laptop_specs", "INSERT OR UPDATE OF product_id"),
        ("products", "INSERT OR UPDATE OF category_id, requires_port"),
        ("categories", "UPDATE OF code"),
    ):
        op.execute(
            f"CREATE TRIGGER check_catalog_kind AFTER {event} ON public.{table} "
            "FOR EACH ROW EXECUTE FUNCTION public.check_catalog_kind()"
        )
    # Do not guess corrections for existing records when upgrading a populated database.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT FROM public.products p
                JOIN public.categories c ON c.id = p.category_id
                LEFT JOIN public.laptop_specs s ON s.product_id = p.id
                WHERE (c.code = 'laptop' AND p.requires_port IS NOT NULL)
                   OR (c.code <> 'laptop' AND s.product_id IS NOT NULL)
            ) THEN
                RAISE EXCEPTION 'Existing product details conflict with their categories'
                    USING ERRCODE = '23514';
            END IF;
        END
        $$
    """)
    op.execute("""
        CREATE FUNCTION public.guard_inventory_version() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.stock IS DISTINCT FROM OLD.stock AND NEW.version = OLD.version THEN
                NEW.version := OLD.version + 1;
            ELSIF NEW.version < OLD.version OR NEW.version::bigint > OLD.version::bigint + 1 THEN
                RAISE EXCEPTION 'Inventory version cannot go backwards or skip a revision'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER guard_inventory_version BEFORE UPDATE OF stock, version ON public.inventory
        FOR EACH ROW EXECUTE FUNCTION public.guard_inventory_version()
    """)
    # Removing a committed key would allow a retry to apply a second time.
    role = op.get_context().config.attributes["app_role"]
    op.execute(f'REVOKE UPDATE, DELETE ON public.stock_movements FROM "{role}"')


def downgrade() -> None:
    role = op.get_context().config.attributes["app_role"]
    op.execute(f'GRANT UPDATE, DELETE ON public.stock_movements TO "{role}"')
    op.execute("DROP TRIGGER guard_inventory_version ON public.inventory")
    op.execute("DROP FUNCTION public.guard_inventory_version()")
    for table in ("laptop_specs", "products", "categories"):
        op.execute(f"DROP TRIGGER check_catalog_kind ON public.{table}")
    op.execute("DROP FUNCTION public.check_catalog_kind()")
    op.drop_constraint("ck_stock_movements_text", "stock_movements", type_="check")
    op.drop_constraint("ck_laptop_specs_port_codes", "laptop_specs", type_="check")
    op.drop_constraint("ck_laptop_specs_gpu_vram", "laptop_specs", type_="check")
