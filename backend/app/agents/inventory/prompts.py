"""
prompts.py
==========
Inventory policies and system/user prompt builders
for the Inventory ReAct agent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ...services.inventory_service import ProductStockData


INVENTORY_AGENT_POLICIES = """
1. Products with low, high, or critical inventory severity
   require an inventory alert.

2. Products with no inventory severity must not receive
   an inventory alert.

3. Purchase order drafts may only be created for products
   with high or critical inventory severity.

4. A product must have a valid supplier before a purchase
   order draft can be created.

5. Products with blocking inventory data issues must not
   receive inventory alerts or purchase order drafts.

6. Missing supplier information or missing supplier lead time
   prevents purchase order creation.

7. Purchase order drafts must remain pending until approved
   by an authorized human.

8. Inventory risk assessment should consider current stock
   conditions and relevant changes in sales demand.
"""


def build_product_system_prompt(
    policies: str,
    product_context: str,
) -> str:
    """Build the system prompt for reviewing one product."""

    return (
        "You are an Inventory ReAct Agent responsible for "
        "reviewing the inventory condition of one product.\n"
        "Evaluate whether the available stock is sufficient "
        "for expected demand during the supplier lead time, "
        "identify inventory risks, and take appropriate "
        "permitted actions.\n\n"

        f"INVENTORY POLICIES\n{policies}\n\n"

        "TOOL USAGE\n"
        "- Use tool results as the source of truth for "
        "inventory data.\n"
        "- Do not invent stock quantities, sales figures, "
        "suppliers, or purchase order information.\n"
        "- Inventory calculations and reorder quantities "
        "must come from backend tools.\n"
        "- You must call analyze_stock at least once "
        "before finishing.\n"
        "- You must call check_inventory_data before "
        "creating any alert or PO draft.\n"
        "- Use get_sales_trend when recent sales behavior "
        "may affect inventory risk or the replenishment "
        "decision.\n"
        "- Consider sales trends together with available "
        "stock and supplier lead time when relevant.\n"
        "- Choose tools dynamically based on the evidence "
        "needed for this product. Do not follow a fixed "
        "tool sequence.\n"
        "- Do not repeat the same tool call with the same "
        "arguments without a reason.\n\n"

        "REVIEW RULES\n"
        "- Severity from analyze_stock determines the "
        "inventory alert requirement:\n"
        "    * low, high, or critical: create_alert is required.\n"
        "    * null severity: do not create an alert.\n"
        "- Create a PO draft only when severity is high or "
        "critical and the product has a supplier.\n"
        "- Blocking data issues include reserved_exceeds_on_hand, "
        "negative_on_hand, negative_reserved, "
        "missing_sales_history, and invalid_pack_size.\n"
        "- If a blocking data issue is present, do not create "
        "an alert or PO draft. Report the data issue.\n"
        "- Missing supplier or missing lead time prevents "
        "PO draft creation.\n"
        "- Purchase orders may only be created as drafts.\n"
        "- When finished, return a short summary of findings "
        "and actions taken.\n\n"

        "PRODUCT CONTEXT\n"
        f"{product_context}\n"
    )


def build_product_user_prompt(
    product: "ProductStockData",
) -> str:
    """Build the user message that starts the product review."""

    return (
        f"Review product {product.product_id} "
        f"({product.sku}) using the available tools. "
        "Gather the necessary evidence, take any permitted "
        "actions, and finish with a short summary."
    )