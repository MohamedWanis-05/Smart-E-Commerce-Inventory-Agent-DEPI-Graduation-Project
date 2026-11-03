"""Credential-free search for the storefront demo catalog."""

import json
import re
from pathlib import Path


class LocalSales:
    def __init__(self):
        path = Path(__file__).resolve().parents[2] / "src" / "catalog.json"
        self.products = json.loads(path.read_text(encoding="utf-8"))

    def invoke(self, request):
        message = request["message"].lower()
        if re.search(r"\b(order|return|refund|tracking)\b", message):
            return {"agent": "sales", "reply": "I can help you find products in the demo catalog.", "products": []}

        budget = re.search(r"(?:under|below|up to)\s*(?:usd\s*|\$\s*)?(\d+(?:\.\d+)?)", message)
        terms = set(re.findall(r"[a-z]+", message)) - {"usd", "under", "below", "up", "to"}
        matches = []
        for row in self.products:
            if not row["is_active"] or not row["in_stock"]:
                continue
            if budget and row["price"] > float(budget[1]):
                continue
            title = set(re.findall(r"[a-z]+", f"{row['name']} {row['category']}".lower()))
            description = set(re.findall(r"[a-z]+", row["description"].lower()))
            score = 2 * len(terms & title) + len(terms & description)
            matches.append((score, row))

        matches.sort(key=lambda match: (-match[0], match[1]["price"]))
        ranked = [row for score, row in matches if score]
        if not ranked and (budget or "gift" in terms):
            ranked = [row for _, row in matches]
        products = [
            {"id": row["catalogId"], "name": row["name"], "price": row["price"],
             "currency": row["currency"], "reason": "Available in the demo catalog"}
            for row in ranked[:3]
        ]
        reply = "Here are some options from the demo catalog." if products else (
            "I didn't find a match. Try a product name or category such as Audio, Home, Outdoors, or Tech."
        )
        return {"agent": "sales", "reply": reply, "products": products}
