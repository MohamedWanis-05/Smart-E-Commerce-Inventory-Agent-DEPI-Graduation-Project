from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, status

from ..schemas.catalog import (CategoryOut, ProductCreate, ProductOut, ProductPage,
                               ProductUpdate)
from ..services import catalog_service as catalog
from .deps import AdminUser, DbSession

router = APIRouter(tags=["products"])


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: DbSession):
    return catalog.list_categories(db)


@router.get("/products", response_model=ProductPage)
def list_products(
    db: DbSession,
    q: Annotated[str | None, Query(max_length=100, description="Search name, description or SKU")] = None,
    category: Annotated[str | None, Query(description="Category slug or name")] = None,
    min_price: Annotated[Decimal | None, Query(ge=0)] = None,
    max_price: Annotated[Decimal | None, Query(ge=0)] = None,
    in_stock: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    items, total = catalog.list_products(db, q=q, category=category, min_price=min_price,
                                         max_price=max_price, in_stock=in_stock,
                                         limit=limit, offset=offset)
    return {"items": [catalog.product_to_dict(p) for p in items], "total": total,
            "limit": limit, "offset": offset}


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: int, db: DbSession):
    return catalog.product_to_dict(catalog.get_product(db, product_id))


# -- admin ------------------------------------------------------------------
@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED,
             tags=["admin"])
def create_product(body: ProductCreate, db: DbSession, admin: AdminUser):
    product = catalog.create_product(db, body.model_dump(), admin.id)
    db.commit()
    return catalog.product_to_dict(product)


@router.patch("/products/{product_id}", response_model=ProductOut, tags=["admin"])
def update_product(product_id: int, body: ProductUpdate, db: DbSession, admin: AdminUser):
    """Send only the fields to change. Set is_active=false to hide a product."""
    product = catalog.update_product(db, product_id, body.model_dump(exclude_unset=True))
    db.commit()
    return catalog.product_to_dict(product)
