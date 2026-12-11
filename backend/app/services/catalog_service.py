"""
catalog_service.py
==================
Product and category queries plus admin product management.

Stock shown to customers is quantity_on_hand - quantity_reserved.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from ..models import Category, Inventory, InventoryTransaction, Product
from .errors import Conflict, InvalidRequest, NotFound


def available_stock(product: Product) -> int:
    inv = product.inventory
    return max(0, inv.quantity_on_hand - inv.quantity_reserved) if inv else 0


def product_to_dict(product: Product) -> dict:
    stock = available_stock(product)
    return {
        "id": product.id, "sku": product.sku, "name": product.name,
        "description": product.description, "price": product.price,
        "currency": product.currency, "image_url": product.image_url,
        "is_active": product.is_active, "category": product.category,
        "in_stock": stock > 0, "stock_available": stock,
    }


def list_categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.name)))


def list_products(db: Session, *, q: str | None = None, category: str | None = None,
                  min_price: Decimal | None = None, max_price: Decimal | None = None,
                  in_stock: bool | None = None, include_inactive: bool = False,
                  limit: int = 20, offset: int = 0) -> tuple[list[Product], int]:
    stmt = select(Product).outerjoin(Inventory).outerjoin(Category)
    if not include_inactive:
        stmt = stmt.where(Product.is_active)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(or_(Product.name.ilike(pattern), Product.description.ilike(pattern),
                              Product.sku.ilike(pattern)))
    if category:
        stmt = stmt.where(or_(Category.slug == category, Category.name.ilike(category)))
    if min_price is not None:
        stmt = stmt.where(Product.price >= min_price)
    if max_price is not None:
        stmt = stmt.where(Product.price <= max_price)
    if in_stock is not None:
        available = func.coalesce(Inventory.quantity_on_hand - Inventory.quantity_reserved, 0)
        stmt = stmt.where(available > 0 if in_stock else available <= 0)

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.options(joinedload(Product.category), joinedload(Product.inventory))
                      .order_by(Product.id).limit(limit).offset(offset)).unique()
    return list(rows), int(total or 0)


def get_product(db: Session, product_id: int, *, include_inactive: bool = False) -> Product:
    product = db.scalar(select(Product).where(Product.id == product_id)
                        .options(joinedload(Product.category), joinedload(Product.inventory)))
    if product is None or (not product.is_active and not include_inactive):
        raise NotFound(f"Product {product_id} not found")
    return product


def _check_category(db: Session, category_id: int | None) -> None:
    if category_id is not None and db.get(Category, category_id) is None:
        raise InvalidRequest(f"Category {category_id} does not exist")


def create_product(db: Session, data: dict, admin_id: int) -> Product:
    if db.scalar(select(Product.id).where(Product.sku == data["sku"])) is not None:
        raise Conflict(f"SKU {data['sku']} already exists")
    _check_category(db, data.get("category_id"))
    stock = data.pop("initial_stock")
    inventory = Inventory(quantity_on_hand=stock,
                          reorder_point=data.pop("reorder_point"),
                          reorder_quantity=data.pop("reorder_quantity"))
    product = Product(**data)
    product.inventory = inventory
    db.add(product)
    db.flush()
    if stock:
        db.add(InventoryTransaction(product_id=product.id, change_amount=stock,
                                    reason="restock", notes="Initial stock",
                                    created_by=admin_id))
    db.flush()
    return get_product(db, product.id, include_inactive=True)


def update_product(db: Session, product_id: int, changes: dict) -> Product:
    product = get_product(db, product_id, include_inactive=True)
    if "category_id" in changes:
        _check_category(db, changes["category_id"])
    for key, value in changes.items():
        setattr(product, key, value)
    db.flush()
    return get_product(db, product_id, include_inactive=True)
