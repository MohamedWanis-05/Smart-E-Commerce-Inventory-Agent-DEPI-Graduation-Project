"""purchase orders: use pending_approval instead of draft

Agent-created POs now start in 'pending_approval' (Blueprint 6.3). The
'draft' status is removed; existing draft rows are moved to pending_approval.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_STATUSES = "'pending_approval', 'approved', 'ordered', 'received', 'cancelled'"
OLD_STATUSES = "'draft', 'pending_approval', 'approved', 'ordered', 'received', 'cancelled'"


def upgrade() -> None:
    op.execute("UPDATE purchase_orders SET status = 'pending_approval' WHERE status = 'draft'")
    op.drop_constraint(op.f("ck_purchase_orders_status"), "purchase_orders", type_="check")
    op.create_check_constraint("status", "purchase_orders", f"status IN ({NEW_STATUSES})")
    op.alter_column("purchase_orders", "status", server_default="pending_approval")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_purchase_orders_status"), "purchase_orders", type_="check")
    op.create_check_constraint("status", "purchase_orders", f"status IN ({OLD_STATUSES})")
    op.alter_column("purchase_orders", "status", server_default="draft")
