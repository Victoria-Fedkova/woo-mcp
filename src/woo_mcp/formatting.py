"""Turn raw WooCommerce JSON into short, readable records.

A raw product or order from the REST API is several kilobytes of fields an AI
assistant never needs (links, meta data, image sizes, tax internals). Sending
only what matters keeps answers fast and cheap and leaves room in the context
window for the actual conversation.
"""

from __future__ import annotations

import html
import re
from decimal import Decimal, InvalidOperation
from typing import Any


def money(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except InvalidOperation:
        return Decimal("0")


def fmt(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01'))}"


def product_summary(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "sku": p.get("sku") or None,
        "type": p.get("type"),
        "status": p.get("status"),
        "price": p.get("price") or None,
        "regular_price": p.get("regular_price") or None,
        "on_sale": bool(p.get("on_sale")),
        "stock_status": p.get("stock_status"),
        "stock_quantity": p.get("stock_quantity") if p.get("manage_stock") else None,
        "total_sales": p.get("total_sales"),
        "categories": [c.get("name") for c in p.get("categories", [])],
    }


def product_detail(p: dict[str, Any], variations: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    detail = product_summary(p)
    detail.update(
        {
            "permalink": p.get("permalink"),
            "short_description": _strip_html(p.get("short_description", "")),
            "low_stock_amount": p.get("low_stock_amount"),
            "attributes": {a.get("name"): a.get("options") for a in p.get("attributes", [])},
            "date_created": p.get("date_created"),
        }
    )
    if variations is not None:
        detail["variations"] = [variation_summary(v) for v in variations]
    return detail


def variation_summary(v: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": v.get("id"),
        "sku": v.get("sku") or None,
        "attributes": {a.get("name"): a.get("option") for a in v.get("attributes", [])},
        "price": v.get("price") or None,
        "stock_status": v.get("stock_status"),
        "stock_quantity": v.get("stock_quantity") if v.get("manage_stock") else None,
    }


def order_summary(o: dict[str, Any]) -> dict[str, Any]:
    billing = o.get("billing", {})
    return {
        "id": o.get("id"),
        "number": o.get("number"),
        "status": o.get("status"),
        "date": o.get("date_created"),
        "customer": " ".join(filter(None, [billing.get("first_name"), billing.get("last_name")])) or None,
        "email": billing.get("email") or None,
        "total": o.get("total"),
        "currency": o.get("currency"),
        "items": sum(int(i.get("quantity", 0)) for i in o.get("line_items", [])),
        "payment_method": o.get("payment_method_title") or None,
    }


def order_detail(o: dict[str, Any], notes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    detail = order_summary(o)
    shipping = o.get("shipping", {})
    detail.update(
        {
            "date_paid": o.get("date_paid"),
            "date_completed": o.get("date_completed"),
            "phone": o.get("billing", {}).get("phone") or None,
            "shipping_address": _address(shipping) or _address(o.get("billing", {})),
            "shipping_method": ", ".join(s.get("method_title", "") for s in o.get("shipping_lines", [])) or None,
            "line_items": [
                {
                    "product_id": i.get("product_id"),
                    "variation_id": i.get("variation_id") or None,
                    "name": i.get("name"),
                    "sku": i.get("sku") or None,
                    "quantity": i.get("quantity"),
                    "total": i.get("total"),
                }
                for i in o.get("line_items", [])
            ],
            "discount_total": o.get("discount_total"),
            "shipping_total": o.get("shipping_total"),
            "coupons": [c.get("code") for c in o.get("coupon_lines", [])],
            "refunded": fmt(sum((abs(money(r.get("total"))) for r in o.get("refunds", [])), Decimal("0"))),
            "customer_note": o.get("customer_note") or None,
        }
    )
    if notes is not None:
        detail["notes"] = [
            {
                "date": n.get("date_created"),
                "note": _strip_html(n.get("note", "")),
                "to_customer": bool(n.get("customer_note")),
            }
            for n in notes
        ]
    return detail


def _address(a: dict[str, Any]) -> str | None:
    parts = [a.get("address_1"), a.get("address_2"), a.get("city"), a.get("state"), a.get("postcode"), a.get("country")]
    text = ", ".join(p for p in parts if p)
    return text or None


def _strip_html(text: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or ""))).strip()
