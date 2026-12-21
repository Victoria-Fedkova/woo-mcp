"""A fake WooCommerce store that speaks the same REST API as the real one.

The demo store is plugged into the HTTP client as an httpx transport, so in
demo mode every tool runs the exact same code path as against a live store:
query parameters, pagination headers, status codes and JSON shapes included.
The data is fictional and generated from a fixed seed, with order dates
relative to today so reports always have something to show.
"""

from __future__ import annotations

import copy
import json
import random
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, TypedDict

import httpx

DEMO_URL = "https://demo-store.example"


class Category(TypedDict):
    id: int
    name: str
    slug: str


class MugSpec(TypedDict):
    id: int
    name: str
    sku: str
    category: int


CATEGORIES: list[Category] = [
    {"id": 11, "name": "Coffee", "slug": "coffee"},
    {"id": 12, "name": "Tea", "slug": "tea"},
    {"id": 13, "name": "Brewing gear", "slug": "brewing-gear"},
    {"id": 14, "name": "Merch", "slug": "merch"},
]

# (id, name, sku, category id, price, stock, low_stock_amount)
_SIMPLE = [
    (101, "Ethiopia Yirgacheffe, 250 g", "COF-ETH-250", 11, "14.50", 42, 10),
    (102, "Colombia Huila, 250 g", "COF-COL-250", 11, "13.00", 7, 10),
    (103, "House Espresso Blend, 1 kg", "COF-ESP-1K", 11, "39.00", 18, 5),
    (104, "Decaf Brazil, 250 g", "COF-DEC-250", 11, "12.00", 0, 5),
    (105, "Kenya AA, 250 g", "COF-KEN-250", 11, "16.00", 3, 5),
    (106, "Sencha Green Tea, 100 g", "TEA-SEN-100", 12, "9.50", 55, 10),
    (107, "Earl Grey, 100 g", "TEA-EGR-100", 12, "8.00", 26, 10),
    (108, "Pour-over Dripper", "GEAR-DRIP", 13, "24.00", 12, 4),
    (109, "Hand Grinder", "GEAR-GRIND", 13, "59.00", 2, 3),
    (110, "Paper Filters (100 pcs)", "GEAR-FILT", 13, "6.00", 140, 20),
    (111, "Gift Card", "GIFT", 14, "25.00", None, None),
]

_MUG: MugSpec = {"id": 120, "name": "Ceramic Mug", "sku": "MERCH-MUG", "category": 14}
_MUG_VARIATIONS = [
    (121, "White", "MUG-WHT", "15.00", 21),
    (122, "Black", "MUG-BLK", "15.00", 1),
    (123, "Sage", "MUG-SAG", "17.00", 0),
]

_CUSTOMERS = [
    ("Olivia", "Martin", "olivia.martin@example.com", "Austin", "TX", "US"),
    ("Liam", "Novak", "liam.novak@example.com", "Denver", "CO", "US"),
    ("Emma", "Fischer", "emma.fischer@example.com", "Berlin", "", "DE"),
    ("Noah", "Kowalski", "noah.k@example.com", "Krakow", "", "PL"),
    ("Ava", "Brown", "ava.brown@example.com", "Leeds", "", "GB"),
    ("Lucas", "Silva", "lucas.silva@example.com", "Lisbon", "", "PT"),
    ("Mia", "Johnson", "mia.j@example.com", "Seattle", "WA", "US"),
    ("Ethan", "Dubois", "ethan.dubois@example.com", "Lyon", "", "FR"),
]

_STATUS_WEIGHTS = [
    ("completed", 60),
    ("processing", 22),
    ("on-hold", 4),
    ("pending", 5),
    ("cancelled", 4),
    ("refunded", 3),
    ("failed", 2),
]


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _product(pid: int, name: str, sku: str, cat: int, price: str, stock: int | None, low: int | None) -> dict[str, Any]:
    managed = stock is not None
    status = "outofstock" if stock is not None and stock <= 0 else "instock"
    category = next(c for c in CATEGORIES if c["id"] == cat)
    return {
        "id": pid,
        "name": name,
        "slug": re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
        "permalink": f"{DEMO_URL}/product/{pid}/",
        "type": "simple",
        "status": "publish",
        "sku": sku,
        "price": price,
        "regular_price": price,
        "sale_price": "",
        "on_sale": False,
        "manage_stock": managed,
        "stock_quantity": stock,
        "stock_status": status,
        "low_stock_amount": low,
        "total_sales": 0,
        "categories": [{"id": category["id"], "name": category["name"], "slug": category["slug"]}],
        "attributes": [],
        "variations": [],
        "short_description": f"<p>{name}. Demo product.</p>",
        "date_created": "2026-01-15T10:00:00",
    }


class DemoStore:
    def __init__(self, seed: int = 7, now: datetime | None = None, order_count: int = 120) -> None:
        self.now = (now or datetime.now(UTC)).replace(tzinfo=None, microsecond=0)
        self.products: dict[int, dict[str, Any]] = {}
        self.variations: dict[int, dict[int, dict[str, Any]]] = {}
        self.orders: dict[int, dict[str, Any]] = {}
        self.notes: dict[int, list[dict[str, Any]]] = {}
        self._next_id = 5000
        self._build_catalog()
        self._build_orders(random.Random(seed), order_count)

    # ----- data ---------------------------------------------------------
    def _build_catalog(self) -> None:
        for row in _SIMPLE:
            p = _product(*row)
            self.products[p["id"]] = p
        mug = _product(_MUG["id"], _MUG["name"], _MUG["sku"], _MUG["category"], "15.00", None, None)
        mug.update(
            type="variable",
            manage_stock=False,
            attributes=[{"name": "Color", "options": [v[1] for v in _MUG_VARIATIONS], "variation": True}],
            variations=[v[0] for v in _MUG_VARIATIONS],
        )
        self.products[mug["id"]] = mug
        self.variations[mug["id"]] = {}
        for vid, color, sku, price, stock in _MUG_VARIATIONS:
            self.variations[mug["id"]][vid] = {
                "id": vid,
                "sku": sku,
                "price": price,
                "regular_price": price,
                "manage_stock": True,
                "stock_quantity": stock,
                "stock_status": "instock" if stock > 0 else "outofstock",
                "attributes": [{"name": "Color", "option": color}],
            }
        mug["stock_status"] = "instock"

    def _build_orders(self, rng: random.Random, count: int) -> None:
        sellable = [p for p in self.products.values() if p["type"] == "simple"]
        statuses, weights = zip(*_STATUS_WEIGHTS, strict=True)
        for n in range(count):
            created = self.now - timedelta(days=rng.uniform(0, 40), hours=rng.uniform(0, 5))
            first, last, email, city, state, country = rng.choice(_CUSTOMERS)
            status = rng.choices(statuses, weights)[0]
            items: list[dict[str, Any]] = []
            for product in rng.sample(sellable, rng.choice([1, 1, 2, 2, 3])):
                qty = rng.choice([1, 1, 1, 2, 3])
                items.append(
                    {
                        "id": len(items) + 1,
                        "product_id": product["id"],
                        "variation_id": 0,
                        "name": product["name"],
                        "sku": product["sku"],
                        "quantity": qty,
                        "total": str(Decimal(product["price"]) * qty),
                    }
                )
                if status in ("processing", "completed", "on-hold"):
                    product["total_sales"] += qty
            if rng.random() < 0.2:
                color = rng.choice(_MUG_VARIATIONS)
                items.append(
                    {
                        "id": len(items) + 1,
                        "product_id": _MUG["id"],
                        "variation_id": color[0],
                        "name": f"Ceramic Mug - {color[1]}",
                        "sku": color[2],
                        "quantity": 1,
                        "total": color[3],
                    }
                )
                if status in ("processing", "completed", "on-hold"):
                    self.products[_MUG["id"]]["total_sales"] += 1
            subtotal = sum(Decimal(i["total"]) for i in items)
            shipping = Decimal("0.00") if subtotal >= 50 else Decimal("5.90")
            oid = 1001 + n
            refunds = []
            if status == "refunded":
                refunds = [{"id": 9000 + n, "reason": "Customer request", "total": f"-{subtotal + shipping}"}]
            elif status == "completed" and rng.random() < 0.08:
                refunds = [{"id": 9000 + n, "reason": "Damaged in transit", "total": f"-{items[0]['total']}"}]
            self.orders[oid] = {
                "id": oid,
                "number": str(oid),
                "status": status,
                "currency": "USD",
                "date_created": _iso(created),
                "date_created_gmt": _iso(created),
                "date_paid": _iso(created + timedelta(minutes=2)) if status not in ("pending", "failed") else None,
                "date_completed": _iso(created + timedelta(days=2)) if status == "completed" else None,
                "total": str(subtotal + shipping),
                "discount_total": "0.00",
                "shipping_total": str(shipping),
                "payment_method_title": rng.choice(["Credit card", "PayPal"]),
                "customer_note": "Please gift wrap" if rng.random() < 0.1 else "",
                "billing": {
                    "first_name": first,
                    "last_name": last,
                    "email": email,
                    "phone": "+1 555 0100",
                    "address_1": f"{rng.randint(1, 200)} Main St",
                    "city": city,
                    "state": state,
                    "postcode": "10001",
                    "country": country,
                },
                "shipping": {
                    "first_name": first,
                    "last_name": last,
                    "address_1": f"{rng.randint(1, 200)} Main St",
                    "city": city,
                    "state": state,
                    "postcode": "10001",
                    "country": country,
                },
                "shipping_lines": [{"method_title": "Free shipping" if shipping == 0 else "Flat rate"}],
                "line_items": items,
                "coupon_lines": [],
                "refunds": refunds,
            }
            self.notes[oid] = [
                {"id": oid * 10, "date_created": _iso(created), "note": "Order created.", "customer_note": False}
            ]

    # ----- HTTP layer ---------------------------------------------------
    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/wp-json/wc/v3", 1)[-1].rstrip("/")
        params = dict(request.url.params)
        body = json.loads(request.content) if request.content else {}
        routes: list[tuple[str, str, Callable[..., Any]]] = [
            ("GET", r"/products", self._list_products),
            ("GET", r"/products/categories", self._list_categories),
            ("GET", r"/products/(\d+)", self._get_product),
            ("PUT", r"/products/(\d+)", self._update_product),
            ("GET", r"/products/(\d+)/variations", self._list_variations),
            ("GET", r"/products/(\d+)/variations/(\d+)", lambda p, b, pid, vid: self.variations[pid][vid]),
            ("PUT", r"/products/(\d+)/variations/(\d+)", self._update_variation),
            ("GET", r"/orders", self._list_orders),
            ("GET", r"/orders/(\d+)", self._get_order),
            ("PUT", r"/orders/(\d+)", self._update_order),
            ("GET", r"/orders/(\d+)/notes", self._list_notes),
            ("POST", r"/orders/(\d+)/notes", self._add_note),
            ("GET", r"/reports/orders/totals", self._order_totals),
            (
                "GET",
                r"/settings/general/woocommerce_currency",
                lambda p, b: {"id": "woocommerce_currency", "value": "USD"},
            ),
        ]
        for method, pattern, handler in routes:
            match = re.fullmatch(pattern, path)
            if match and request.method == method:
                try:
                    result = handler(params, body, *[int(g) for g in match.groups()])
                except KeyError:
                    return _error(404, "woocommerce_rest_invalid_id", "Invalid ID.")
                except ValueError as exc:
                    return _error(400, "rest_invalid_param", str(exc))
                if isinstance(result, tuple):
                    return _page(result[0], params)
                return httpx.Response(200, json=result)
        return _error(404, "rest_no_route", "No route was found matching the URL and request method.")

    # products
    def _list_products(self, params: dict[str, str], body: Any) -> tuple[list[dict[str, Any]], dict[str, str]]:
        items = list(self.products.values())
        if q := params.get("search", "").lower():
            items = [p for p in items if q in p["name"].lower() or q in p["sku"].lower()]
        if sku := params.get("sku"):
            items = [p for p in items if p["sku"] == sku]
        if cat := params.get("category"):
            items = [p for p in items if any(str(c["id"]) == cat for c in p["categories"])]
        if stock := params.get("stock_status"):
            items = [p for p in items if p["stock_status"] == stock]
        if kind := params.get("type"):
            items = [p for p in items if p["type"] == kind]
        if params.get("orderby") == "popularity":
            items.sort(key=lambda p: p["total_sales"], reverse=True)
        return items, params

    def _list_categories(self, params: dict[str, str], body: Any) -> tuple[list[dict[str, Any]], dict[str, str]]:
        items = CATEGORIES
        if q := params.get("search", "").lower():
            items = [c for c in items if q in c["name"].lower() or q in c["slug"]]
        counts = {
            c["id"]: sum(1 for p in self.products.values() if p["categories"][0]["id"] == c["id"]) for c in CATEGORIES
        }
        return [{**c, "count": counts[c["id"]]} for c in items], params

    def _get_product(self, params: dict[str, str], body: Any, pid: int) -> dict[str, Any]:
        return self.products[pid]

    def _list_variations(
        self, params: dict[str, str], body: Any, pid: int
    ) -> tuple[list[dict[str, Any]], dict[str, str]]:
        self.products[pid]  # raises KeyError (404) for an unknown product
        return list(self.variations.get(pid, {}).values()), params

    def _apply_stock(self, item: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        if "stock_quantity" in body:
            qty = int(body["stock_quantity"])
            item.update(manage_stock=True, stock_quantity=qty, stock_status="instock" if qty > 0 else "outofstock")
        return item

    def _update_product(self, params: dict[str, str], body: dict[str, Any], pid: int) -> dict[str, Any]:
        return self._apply_stock(self.products[pid], body)

    def _update_variation(self, params: dict[str, str], body: dict[str, Any], pid: int, vid: int) -> dict[str, Any]:
        return self._apply_stock(self.variations[pid][vid], body)

    # orders
    def _list_orders(self, params: dict[str, str], body: Any) -> tuple[list[dict[str, Any]], dict[str, str]]:
        items = sorted(self.orders.values(), key=lambda o: o["date_created"], reverse=True)
        status = params.get("status", "any")
        if status != "any":
            wanted = set(status.split(","))
            items = [o for o in items if o["status"] in wanted]
        # Like the real API: dates_are_gmt=true compares against the GMT field. The demo store
        # runs in UTC, so both fields hold the same value.
        field = "date_created_gmt" if params.get("dates_are_gmt") == "true" else "date_created"
        if after := params.get("after"):
            items = [o for o in items if o[field] > after[:19]]
        if before := params.get("before"):
            items = [o for o in items if o[field] < before[:19]]
        if q := params.get("search", "").lower():
            items = [
                o
                for o in items
                if q in o["billing"]["email"].lower()
                or q in f"{o['billing']['first_name']} {o['billing']['last_name']}".lower()
                or q == o["number"]
            ]
        if product := params.get("product"):
            items = [o for o in items if any(str(i["product_id"]) == product for i in o["line_items"])]
        return items, params

    def _get_order(self, params: dict[str, str], body: Any, oid: int) -> dict[str, Any]:
        return self.orders[oid]

    def _update_order(self, params: dict[str, str], body: dict[str, Any], oid: int) -> dict[str, Any]:
        order = self.orders[oid]
        if "status" in body:
            order["status"] = body["status"]
            self.notes[oid].append(self._note(f"Order status changed to {body['status']}.", False))
        return order

    def _list_notes(self, params: dict[str, str], body: Any, oid: int) -> list[dict[str, Any]]:
        self.orders[oid]
        return list(reversed(self.notes[oid]))

    def _add_note(self, params: dict[str, str], body: dict[str, Any], oid: int) -> dict[str, Any]:
        self.orders[oid]
        if not body.get("note"):
            raise ValueError("Missing parameter(s): note")
        note = self._note(body["note"], bool(body.get("customer_note")))
        self.notes[oid].append(note)
        return note

    def _note(self, text: str, to_customer: bool) -> dict[str, Any]:
        self._next_id += 1
        return {"id": self._next_id, "date_created": _iso(self.now), "note": text, "customer_note": to_customer}

    def _order_totals(self, params: dict[str, str], body: Any) -> list[dict[str, Any]]:
        names = ["pending", "processing", "on-hold", "completed", "cancelled", "refunded", "failed"]
        return [
            {
                "slug": s,
                "name": s.replace("-", " ").title(),
                "total": sum(1 for o in self.orders.values() if o["status"] == s),
            }
            for s in names
        ]


def _page(items: list[dict[str, Any]], params: dict[str, str]) -> httpx.Response:
    per_page = int(params.get("per_page", 10))
    if not 1 <= per_page <= 100:
        return _error(400, "rest_invalid_param", "per_page must be between 1 (inclusive) and 100 (inclusive)")
    page = int(params.get("page", 1))
    total = len(items)
    pages = max(1, -(-total // per_page))
    chunk = copy.deepcopy(items[(page - 1) * per_page : page * per_page])
    return httpx.Response(200, json=chunk, headers={"X-WP-Total": str(total), "X-WP-TotalPages": str(pages)})


def _error(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"code": code, "message": message, "data": {"status": status}})


def export_seed_data(store: DemoStore | None = None) -> dict[str, Any]:
    """The demo catalog and orders as plain JSON, used to seed a real test store (see dev/)."""
    store = store or DemoStore()
    return {
        "categories": CATEGORIES,
        "products": list(store.products.values()),
        "variations": {str(pid): list(v.values()) for pid, v in store.variations.items()},
        "orders": list(store.orders.values()),
    }


if __name__ == "__main__":
    print(json.dumps(export_seed_data(), indent=1))
