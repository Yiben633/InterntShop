"""Administration endpoints for the product catalog."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select, true
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session, aliased
from sqlalchemy.orm.exc import StaleDataError

from app.api.v1.auth import require_admin
from app.database import DatabaseConfigurationError, get_db
from app.errors import REQUEST_ID_DOC, ErrorEnvelope
from app.models import Category, LaptopSpec, Product
from app.security import require_same_origin

_ERROR = {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC}
_PG_INT_MAX = 2_147_483_647
PortType = Literal["USB-A", "USB-C"]
_ORIGIN_DOC = {
    "parameters": [
        {
            "in": "header",
            "name": "Origin",
            "required": True,
            "schema": {"type": "string"},
            "description": "The request origin must match the API origin.",
        }
    ]
}


def _admin_products_session() -> Iterator[Session]:
    """Translate configuration and database availability failures to a safe 503."""
    try:
        yield from get_db()
    except (DatabaseConfigurationError, OperationalError, PoolTimeout):
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE"},
        ) from None


class AdminProductSpecifications(BaseModel):
    """Optional known laptop specifications for an administration row."""

    model_config = ConfigDict(from_attributes=True)

    ram_gb: int | None
    ssd_gb: int | None
    gpu_type: str | None
    weight_g: int | None
    vram_gb: int | None
    ports: list[str] | None


class AdminProductItem(BaseModel):
    """Product fields needed to identify and manage a catalog row."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku: str
    name: str
    category_code: str
    price_vnd: int
    active: bool
    version: int
    updated_at: datetime
    source: str
    is_synthetic: bool
    requires_port: Literal["USB-A", "USB-C"] | None
    specifications: AdminProductSpecifications | None


class AdminProductPage(BaseModel):
    """One deterministic page of all products, including unpublished rows."""

    page: int
    page_size: int
    total: int
    items: list[AdminProductItem]


class LaptopSpecificationsInput(BaseModel):
    """Validated optional attributes for a laptop draft."""

    model_config = ConfigDict(extra="forbid", strict=True)

    ram_gb: int | None = Field(default=None, gt=0, le=_PG_INT_MAX)
    ssd_gb: int | None = Field(default=None, gt=0, le=_PG_INT_MAX)
    gpu_type: Literal["integrated", "discrete"] | None = None
    weight_g: int | None = Field(default=None, gt=0, le=_PG_INT_MAX)
    vram_gb: int | None = Field(default=None, ge=0, le=_PG_INT_MAX)
    ports: list[PortType] | None = None

    @field_validator("ports")
    @classmethod
    def require_distinct_ports(cls, value: list[PortType] | None) -> list[PortType] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("Each laptop port may appear only once.")
        return value

    @model_validator(mode="after")
    def validate_gpu_and_nonempty_specs(self) -> "LaptopSpecificationsInput":
        if all(
            value is None
            for value in (
                self.ram_gb,
                self.ssd_gb,
                self.gpu_type,
                self.weight_g,
                self.vram_gb,
                self.ports,
            )
        ):
            raise ValueError("At least one laptop specification is required.")
        if self.gpu_type == "integrated" and self.vram_gb not in {None, 0}:
            raise ValueError("Integrated graphics must use zero shared VRAM.")
        if self.gpu_type == "discrete" and self.vram_gb == 0:
            raise ValueError("Discrete graphics must use positive VRAM.")
        return self


class AdminProductDraftCreate(BaseModel):
    """Strict write contract for a hidden, zero-price product draft."""

    model_config = ConfigDict(extra="forbid", strict=True)

    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    category_code: str = Field(min_length=1, max_length=64)
    specifications: LaptopSpecificationsInput | None = None
    requires_port: PortType | None = None
    source: str = Field(default="Admin draft", min_length=1, max_length=128)
    is_synthetic: bool = True

    @field_validator("sku")
    @classmethod
    def require_addressable_sku(cls, value: str) -> str:
        if value != value.strip() or not value.isprintable():
            raise ValueError("SKU must be printable and unpadded.")
        if "/" in value or value in {".", ".."}:
            raise ValueError("SKU must identify a single URL path segment.")
        return value

    @field_validator("name", "category_code", "source")
    @classmethod
    def require_nonblank_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or "\x00" in normalized:
            raise ValueError("Text fields must contain printable content.")
        return normalized

    @model_validator(mode="after")
    def validate_category_fields(self) -> "AdminProductDraftCreate":
        if self.source == "V3 Appendix C" and not self.is_synthetic:
            raise ValueError("Appendix C products must be labelled synthetic.")
        if self.category_code == "laptop":
            if self.specifications is None:
                raise ValueError("Laptop drafts require at least one specification.")
            if self.requires_port is not None:
                raise ValueError("Laptop drafts cannot require a peripheral port.")
        elif self.specifications is not None:
            raise ValueError("Only laptop drafts can include laptop specifications.")
        return self


class AdminProductUpdate(BaseModel):
    """Apply a versioned price, specification, publish or hide operation."""

    model_config = ConfigDict(extra="forbid", strict=True)

    expected_version: int = Field(ge=1, le=_PG_INT_MAX)
    specifications: LaptopSpecificationsInput | None = None
    price_vnd: int | None = Field(default=None, ge=0, le=9_223_372_036_854_775_807)
    publish: Literal[True] | None = None
    hide: Literal[True] | None = None

    @field_validator("publish", "hide", mode="before")
    @classmethod
    def require_boolean_flag(cls, value: object) -> object:
        # Literal[True] also matches the number 1, even in strict mode.
        if value is not None and value is not True:
            raise ValueError("A product action requires the JSON boolean true.")
        return value

    @model_validator(mode="after")
    def require_at_least_one_change(self) -> "AdminProductUpdate":
        if (
            self.specifications is None
            and self.price_vnd is None
            and self.publish is None
            and self.hide is None
        ):
            raise ValueError("At least one product change is required.")
        if self.hide is True and (
            self.specifications is not None or self.price_vnd is not None or self.publish is True
        ):
            raise ValueError("Hiding must be the only product change.")
        return self


def _product_response(
    product: Product, category_code: str, specifications: LaptopSpec | None
) -> AdminProductItem:
    """Project stored rows into the stable administration response schema."""
    return AdminProductItem(
        id=product.id,
        sku=product.sku,
        name=product.name,
        category_code=category_code,
        price_vnd=product.price_vnd,
        active=product.active,
        version=product.version,
        updated_at=product.updated_at,
        source=product.source,
        is_synthetic=product.is_synthetic,
        requires_port=cast(PortType | None, product.requires_port),
        specifications=(
            AdminProductSpecifications.model_validate(specifications)
            if specifications is not None
            else None
        ),
    )


def _is_sku_conflict(exception: IntegrityError) -> bool:
    """Recognize PostgreSQL's named constraint and SQLite's matching key error."""
    original = exception.orig
    diagnostics = getattr(original, "diag", None)
    if getattr(diagnostics, "constraint_name", None) == "uq_products_sku":
        return True
    return "UNIQUE constraint failed: products.sku" in str(original)


router = APIRouter(
    prefix="/admin/products",
    tags=["administration"],
    dependencies=[Depends(require_admin)],
    responses={401: _ERROR, 403: _ERROR, 503: _ERROR},
)


@router.get(
    "",
    response_model=AdminProductPage,
    summary="List all products for administration",
    responses={
        200: {"headers": REQUEST_ID_DOC},
        401: _ERROR,
        403: _ERROR,
        422: _ERROR,
        503: _ERROR,
    },
)
def list_admin_products(
    response: Response,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    session: Session = Depends(_admin_products_session),
) -> AdminProductPage:
    """Return products in SKU order without filtering out inactive rows."""
    # One statement gives the count and page the same snapshot. Keep the count
    # even if the catalog is empty or the offset is beyond its last row.
    totals = select(func.count().label("total")).select_from(Product).subquery()
    page_rows = (
        select(Product)
        .order_by(Product.sku.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .subquery()
    )
    listed = aliased(Product, page_rows)
    rows = session.execute(
        select(totals.c.total, listed, Category.code, LaptopSpec)
        .select_from(totals)
        .outerjoin(listed, true())
        .outerjoin(Category, Category.id == listed.category_id)
        .outerjoin(LaptopSpec, LaptopSpec.product_id == listed.id)
        .order_by(listed.sku.asc())
    ).all()
    total = rows[0][0]
    items = [
        _product_response(product, category_code, specifications)
        for _, product, category_code, specifications in rows
        if product is not None
    ]
    response.headers["Cache-Control"] = "no-store"
    return AdminProductPage(page=page, page_size=page_size, total=total, items=items)


@router.post(
    "",
    response_model=AdminProductItem,
    status_code=201,
    dependencies=[Depends(require_same_origin)],
    openapi_extra=_ORIGIN_DOC,
    responses={
        201: {"headers": REQUEST_ID_DOC},
        401: _ERROR,
        403: _ERROR,
        409: _ERROR,
        422: _ERROR,
        503: _ERROR,
    },
    summary="Create a hidden product draft with laptop specifications",
)
def create_admin_product_draft(
    payload: AdminProductDraftCreate,
    response: Response,
    session: Session = Depends(_admin_products_session),
) -> AdminProductItem:
    """Atomically create one hidden draft and its optional laptop details."""
    try:
        with session.begin():
            category = session.scalar(
                select(Category).where(Category.code == payload.category_code)
            )
            if category is None:
                raise HTTPException(status_code=422) from None

            product = Product(
                id=uuid4(),
                category_id=category.id,
                sku=payload.sku,
                name=payload.name,
                price_vnd=0,
                active=False,
                version=1,
                source=payload.source,
                is_synthetic=payload.is_synthetic,
            )
            if category.code != "laptop":
                product.requires_port = payload.requires_port
            session.add(product)
            session.flush()

            request_specs = payload.specifications
            stored_specs = None
            if request_specs is not None:
                stored_specs = LaptopSpec(
                    product_id=product.id,
                    ram_gb=request_specs.ram_gb,
                    ssd_gb=request_specs.ssd_gb,
                    gpu_type=request_specs.gpu_type,
                    weight_g=request_specs.weight_g,
                    vram_gb=request_specs.vram_gb,
                    ports=request_specs.ports,
                )
                session.add(stored_specs)
                session.flush()

            result = _product_response(product, category.code, stored_specs)
    except IntegrityError as exception:
        if _is_sku_conflict(exception):
            raise HTTPException(
                status_code=409,
                detail={"code": "SKU_EXISTS"},
            ) from None
        raise

    response.headers["Cache-Control"] = "no-store"
    return result


@router.patch(
    "/{sku}",
    response_model=AdminProductItem,
    dependencies=[Depends(require_same_origin)],
    openapi_extra=_ORIGIN_DOC,
    responses={
        200: {"headers": REQUEST_ID_DOC},
        401: _ERROR,
        403: _ERROR,
        404: _ERROR,
        409: _ERROR,
        422: _ERROR,
        503: _ERROR,
    },
    summary="Update, publish or hide a product with optimistic version checking",
)
def update_admin_product(
    sku: Annotated[str, Path(max_length=64, pattern=r"^[^\x00]+$")],
    payload: AdminProductUpdate,
    response: Response,
    session: Session = Depends(_admin_products_session),
) -> AdminProductItem:
    """Update a product only at its current version and enforce state requirements."""
    try:
        with session.begin():
            product = session.scalar(select(Product).where(Product.sku == sku))
            if product is None:
                raise HTTPException(status_code=404) from None
            if product.version != payload.expected_version:
                raise HTTPException(
                    status_code=409,
                    detail={"code": "VERSION_CONFLICT"},
                ) from None

            category = session.get(Category, product.category_id)
            if category is None:
                raise HTTPException(status_code=404) from None
            if payload.specifications is not None and category.code != "laptop":
                raise HTTPException(status_code=422) from None

            if payload.price_vnd is not None:
                product.price_vnd = payload.price_vnd
            if payload.publish is True:
                if product.price_vnd <= 0 or not category.code.strip():
                    raise HTTPException(
                        status_code=422,
                        detail={"code": "PUBLISH_REQUIREMENTS_FAILED"},
                    ) from None
                product.active = True
            elif payload.hide is True:
                product.active = False
            elif product.active and product.price_vnd <= 0:
                raise HTTPException(status_code=422) from None

            # Claim this version before either tab can insert the first specs row.
            # Both writes still roll back together if the details cannot be saved.
            product.updated_at = func.statement_timestamp()
            session.flush()
            specifications = session.get(LaptopSpec, product.id)
            if payload.specifications is not None:
                if specifications is None:
                    specifications = LaptopSpec(product_id=product.id)
                    session.add(specifications)
                request_specs = payload.specifications
                specifications.ram_gb = request_specs.ram_gb
                specifications.ssd_gb = request_specs.ssd_gb
                specifications.gpu_type = request_specs.gpu_type
                specifications.weight_g = request_specs.weight_g
                specifications.vram_gb = request_specs.vram_gb
                specifications.ports = cast(list[str] | None, request_specs.ports)
                session.flush()

            session.refresh(product)
            result = _product_response(product, category.code, specifications)
    except StaleDataError:
        raise HTTPException(
            status_code=409,
            detail={"code": "VERSION_CONFLICT"},
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return result
