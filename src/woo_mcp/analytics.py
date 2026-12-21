"""Pure functions that turn lists of orders and products into reports."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from .formatting import fmt, money

# Orders in these statuses count as sales. Pending, cancelled, failed and
# draft orders were never paid; refunded orders are fully refunded.
PAID_STATUSES = ("processing", "completed", "on-hold")


def sales_report(orders: list[dict[str, Any]], start: date, end: date, top: int = 5) -> dict[str, Any]:
    paid = [o for o in orders if o.get("status") in PAID_STATUSES]
    gross = sum((money(o.get("total")) for o in paid), Decimal("0"))
    refunds = sum((abs(money(r.get("total"))) for o in paid for r in o.get("refunds", [])), Decimal("0"))
    net = gross - refunds

    by_day: dict[str, dict[str, Any]] = {}
    for o in paid:
        day = str(o.get("date_created", ""))[:10]
        bucket = by_day.setdefault(day, {"date": day, "orders": 0, "revenue": Decimal("0")})
        bucket["orders"] += 1
        bucket["revenue"] += money(o.get("total"))

    products: dict[Any, dict[str, Any]] = defaultdict(lambda: {"quantity": 0, "revenue": Decimal("0")})
    customers: set[str] = set()
    for o in paid:
        email = o.get("billing", {}).get("email")
        if email:
            customers.add(email.lower())
        for item in o.get("line_items", []):
            row = products[item.get("product_id")]
            row["name"] = item.get("name")
            row["product_id"] = item.get("product_id")
            row["quantity"] += int(item.get("quantity", 0))
            row["revenue"] += money(item.get("total"))

    ranked = sorted(products.values(), key=lambda r: (r["revenue"], r["quantity"]), reverse=True)
    status_counts: dict[str, int] = defaultdict(int)
    for o in orders:
        status_counts[o.get("status", "unknown")] += 1

    return {
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "currency": paid[0].get("currency") if paid else None,
        "paid_orders": len(paid),
        "gross_revenue": fmt(gross),
        "refunds": fmt(refunds),
        "net_revenue": fmt(net),
        "average_order_value": fmt(gross / len(paid)) if paid else "0.00",
        "unique_customers": len(customers),
        "orders_by_status": dict(sorted(status_counts.items())),
        "top_products": [
            {"product_id": r["product_id"], "name": r["name"], "quantity": r["quantity"], "revenue": fmt(r["revenue"])}
            for r in ranked[:top]
        ],
        "daily": [
            {"date": d["date"], "orders": d["orders"], "revenue": fmt(d["revenue"])}
            for d in sorted(by_day.values(), key=lambda d: d["date"])
        ],
    }


def is_low_stock(item: dict[str, Any], threshold: int) -> bool:
    if item.get("stock_status") == "outofstock":
        return True
    if not item.get("manage_stock") or item.get("stock_quantity") is None:
        return False
    return int(item["stock_quantity"]) <= threshold
