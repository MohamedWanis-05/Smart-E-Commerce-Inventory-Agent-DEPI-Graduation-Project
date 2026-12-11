"""
seed.py
=======
Fill PostgreSQL with the storefront demo catalog (src/catalog.json), one demo
supplier and 45 days of sales history, so the Inventory Agent has real data.

    python -m backend.app.db.seed           # refuses if products already exist
    python -m backend.app.db.seed --reset   # wipes all data, then seeds

Product IDs equal the catalog's `catalogId`, which the Qdrant seed also uses,
so Sales Agent results and database rows refer to the same products.
Two demo accounts are created (passwords can be overridden in .env):
    admin@souq.local     SEED_ADMIN_PASSWORD     (default admin12345)
    customer@souq.local  SEED_CUSTOMER_PASSWORD  (default customer12345)
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..core.config import ROOT_DIR
from ..core.security import hash_password
from ..models import (Base, Category, Inventory, InventoryTransaction, Product, Supplier,
                      SupplierProduct, User)
from .session import session_scope

HISTORY_DAYS = 45
# Units sold per day on average, and how much stock is left today. Two products
# end up low on stock so the agent has something to alert on.
DEMO_STOCK = {
    1: {"daily": 3, "left": 120},
    2: {"daily": 4, "left": 9},
    3: {"daily": 2, "left": 6},
    4: {"daily": 1, "left": 60},
    5: {"daily": 2, "left": 80},
    6: {"daily": 1, "left": 45},
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def seed(db: Session, today: datetime | None = None) -> dict[str, int]:
    catalog = json.loads((ROOT_DIR / "src" / "catalog.json").read_text(encoding="utf-8"))
    today = today or datetime.now(timezone.utc)
    rng = random.Random(42)   # deterministic demo data

    categories: dict[str, Category] = {}
    for name in sorted({row["category"] for row in catalog}):
        categories[name] = Category(name=name, slug=_slug(name))
    db.add_all(categories.values())

    supplier = Supplier(name="Cairo Wholesale Trading", contact_email="orders@example.com",
                        phone="+20 2 0000 0000", address="Nasr City, Cairo")
    db.add(supplier)
    db.flush()

    transactions = 0
    for row in catalog:
        pid = row["catalogId"]
        price = Decimal(str(row["price"]))
        product = Product(id=pid, sku=row["id"].upper(), name=row["name"],
                          description=row["description"], price=price,
                          currency=row.get("currency", "USD"), is_active=row["is_active"],
                          category=categories[row["category"]])
        db.add(product)
        db.flush()

        plan = DEMO_STOCK.get(pid, {"daily": 1, "left": 50})
        sales = [max(0, round(rng.gauss(plan["daily"], plan["daily"] / 2)))
                 for _ in range(HISTORY_DAYS)]
        left = plan["left"] if row["in_stock"] else 0
        opening = left + sum(sales)

        start = today - timedelta(days=HISTORY_DAYS)
        db.add(InventoryTransaction(product_id=pid, change_amount=opening, reason="restock",
                                    notes="Opening stock (seed)", created_at=start))
        for day, units in enumerate(sales, start=1):
            if units:
                when = datetime.combine((start + timedelta(days=day)).date(), time(12),
                                        tzinfo=timezone.utc)
                db.add(InventoryTransaction(product_id=pid, change_amount=-units,
                                            reason="sale", reference_type="seed",
                                            created_at=when))
                transactions += 1

        db.add(Inventory(product_id=pid, quantity_on_hand=left, quantity_reserved=0,
                         reorder_point=10, reorder_quantity=50))
        db.add(SupplierProduct(supplier_id=supplier.id, product_id=pid,
                               unit_cost=(price * Decimal("0.6")).quantize(Decimal("0.01")),
                               lead_time_days=7, pack_size=5, is_preferred=True))

    # Explicit IDs were inserted, so move the sequence past them.
    db.execute(text("SELECT setval(pg_get_serial_sequence('products', 'id'), "
                    "(SELECT MAX(id) FROM products))"))
    db.add_all([
        User(email="admin@souq.local", full_name="Store Admin", role="admin",
             password_hash=hash_password(os.getenv("SEED_ADMIN_PASSWORD", "admin12345"))),
        User(email="customer@souq.local", full_name="Demo Customer", role="customer",
             password_hash=hash_password(os.getenv("SEED_CUSTOMER_PASSWORD", "customer12345"))),
    ])
    db.flush()
    return {"users": 2, "categories": len(categories), "products": len(catalog), "suppliers": 1,
            "sale_transactions": transactions}


def reset(db: Session) -> None:
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    db.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


def main() -> None:
    from ..core.config import get_settings
    get_settings()   # load .env
    parser = argparse.ArgumentParser(description="Seed the demo database.")
    parser.add_argument("--reset", action="store_true", help="delete all data first")
    args = parser.parse_args()
    with session_scope() as db:
        if args.reset:
            reset(db)
        elif db.scalar(select(func.count()).select_from(Product)):
            raise SystemExit("Products already exist. Use --reset to wipe and reseed.")
        counts = seed(db)
    print("Seeded:", ", ".join(f"{v} {k}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
