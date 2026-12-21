"""The MCP server: WooCommerce tools an AI assistant can call."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import analytics
from .client import WooClient, WooError
from .config import Settings
from .demo import DEMO_URL, DemoStore
from .formatting import order_detail, order_summary, product_detail, product_summary

INSTRUCTIONS = """\
Tools for a WooCommerce store: products, stock, orders and sales.
Use store_overview first to learn the currency and how busy the store is.
Money values are strings in the store currency. Dates are the store's local time.
Write tools (update_stock, update_order_status, add_order_note) exist only when the
owner enabled them; before calling one, tell the user exactly what will change.
"""

OrderStatus = Literal["any", "pending", "processing", "on-hold", "completed", "cancelled", "refunded", "failed"]
# httpx logs every request at INFO, which would leak URLs into the client log.
logging.getLogger("httpx").setLevel(logging.WARNING)

MAX_PARALLEL_REQUESTS = 5

READ = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True)


def _since(days: int) -> str:
    """Start of a period ending now, in UTC. Send it with dates_are_gmt=true: without that
    flag WooCommerce reads `after` in the store's own time zone."""
    return (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def build_server(settings: Settings, client: WooClient | None = None) -> MCPServer:
    if client is None:
        if settings.demo:
            settings = Settings(store_url=DEMO_URL, demo=True, allow_writes=settings.allow_writes)
            client = WooClient(settings, transport=DemoStore().transport)
        else:
            client = WooClient(settings)
    woo = client

    server = MCPServer(
        name="woocommerce",
        title="WooCommerce Store",
        instructions=INSTRUCTIONS,
        version="0.1.0",
    )

    async def call(coro: Any) -> Any:
        try:
            return await coro
        except WooError as exc:
            raise ToolError(str(exc)) from exc

    async def category_id(name: str) -> int:
        cats = await call(woo.get("/products/categories", search=name, per_page=20))
        exact = [c for c in cats if c["name"].lower() == name.lower() or c["slug"] == name.lower()]
        matches = exact or cats
        if not matches:
            raise ToolError(f"No product category matches '{name}'.")
        if len(matches) > 1:
            # Don't guess: a wrong category silently gives wrong answers. Let the model pick.
            names = ", ".join(f"'{c['name']}'" for c in matches)
            raise ToolError(f"Several categories match '{name}': {names}. Call again with the exact name.")
        category: int = matches[0]["id"]
        return category

    # ----- read tools -------------------------------------------------------
    @server.tool(title="Store overview", annotations=READ)
    async def store_overview() -> dict[str, Any]:
        """Currency, catalog size, product categories and order counts by status."""
        currency, (_, product_count), categories, totals = await asyncio.gather(
            call(woo.get("/settings/general/woocommerce_currency")),
            call(woo.get_page("/products", per_page=1)),
            call(woo.get("/products/categories", per_page=100)),
            call(woo.get("/reports/orders/totals")),
        )
        return {
            "store_url": settings.store_url,
            "mode": "demo" if settings.demo else "live",
            "writes_enabled": settings.allow_writes,
            "currency": currency.get("value"),
            "products": product_count,
            "categories": {c["name"]: c.get("count") for c in categories},
            "orders_by_status": {t["slug"]: t["total"] for t in totals},
        }

    @server.tool(title="Search products", annotations=READ)
    async def search_products(
        query: Annotated[str, Field(description="Words from the product name or SKU. Empty lists all.")] = "",
        category: Annotated[str, Field(description="Category name, e.g. 'Coffee'.")] = "",
        stock_status: Annotated[
            Literal["", "instock", "outofstock", "onbackorder"], Field(description="Filter by stock status.")
        ] = "",
        sort: Annotated[
            Literal["relevance", "bestsellers"], Field(description="'bestsellers' sorts by total sales.")
        ] = "relevance",
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        """Find products by name or SKU, optionally filtered by category and stock status."""
        params: dict[str, Any] = {"search": query, "stock_status": stock_status, "per_page": limit}
        if category:
            params["category"] = await category_id(category)
        if sort == "bestsellers":
            params["orderby"] = "popularity"
        items, total = await call(woo.get_page("/products", **params))
        return {"total_matches": total, "showing": len(items), "products": [product_summary(p) for p in items]}

    @server.tool(title="Get product", annotations=READ)
    async def get_product(product_id: Annotated[int, Field(description="WooCommerce product ID.")]) -> dict[str, Any]:
        """Full details of one product, including every variation of a variable product."""
        product = await call(woo.get(f"/products/{product_id}"))
        variations = None
        if product.get("type") == "variable":
            variations = await call(woo.get_all(f"/products/{product_id}/variations", limit=200))
        return product_detail(product, variations)

    @server.tool(title="Low stock report", annotations=READ)
    async def low_stock_report(
        threshold: Annotated[int, Field(ge=0, description="Report items with this many units or fewer.")] = 5,
    ) -> dict[str, Any]:
        """Products and variations that are out of stock or at/below the threshold, lowest first."""
        products = await call(woo.get_all("/products", limit=2000, status="publish"))
        low: list[dict[str, Any]] = []
        variable = [p for p in products if p.get("type") == "variable"]
        for p in products:
            if p.get("type") != "variable" and analytics.is_low_stock(p, threshold):
                low.append(
                    {
                        "product_id": p["id"],
                        "variation_id": None,
                        "name": p["name"],
                        "sku": p.get("sku") or None,
                        "stock_quantity": p.get("stock_quantity"),
                        "stock_status": p.get("stock_status"),
                    }
                )
        # A store can have hundreds of variable products: fetch their variations a few at a
        # time so the report doesn't trip the host's rate limiting.
        gate = asyncio.Semaphore(MAX_PARALLEL_REQUESTS)

        async def variations_of(product_id: int) -> list[dict[str, Any]]:
            async with gate:
                result: list[dict[str, Any]] = await call(woo.get_all(f"/products/{product_id}/variations", limit=200))
                return result

        variation_lists = await asyncio.gather(*(variations_of(p["id"]) for p in variable))
        for parent, variations in zip(variable, variation_lists, strict=True):
            for v in variations:
                if analytics.is_low_stock(v, threshold):
                    label = ", ".join(a.get("option", "") for a in v.get("attributes", []))
                    low.append(
                        {
                            "product_id": parent["id"],
                            "variation_id": v["id"],
                            "name": f"{parent['name']} ({label})",
                            "sku": v.get("sku") or None,
                            "stock_quantity": v.get("stock_quantity"),
                            "stock_status": v.get("stock_status"),
                        }
                    )
        low.sort(key=lambda r: (r["stock_quantity"] if r["stock_quantity"] is not None else -1, r["name"]))
        return {
            "threshold": threshold,
            "out_of_stock": sum(1 for r in low if r["stock_status"] == "outofstock"),
            "low_stock": sum(1 for r in low if r["stock_status"] != "outofstock"),
            "items": low,
        }

    @server.tool(title="List orders", annotations=READ)
    async def list_orders(
        status: Annotated[OrderStatus, Field(description="Order status, or 'any'.")] = "any",
        days: Annotated[int | None, Field(ge=1, le=3650, description="Only orders from the last N days.")] = None,
        customer: Annotated[str, Field(description="Customer name or email to search for.")] = "",
        product_id: Annotated[int | None, Field(description="Only orders that contain this product.")] = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        """Recent orders, newest first, with filters for status, period, customer and product."""
        params = {
            "status": status,
            "after": _since(days) if days else None,
            "dates_are_gmt": "true" if days else None,
            "search": customer,
            "product": product_id,
            "per_page": limit,
        }
        items, total = await call(woo.get_page("/orders", **params))
        return {"total_matches": total, "showing": len(items), "orders": [order_summary(o) for o in items]}

    @server.tool(title="Get order", annotations=READ)
    async def get_order(order_id: Annotated[int, Field(description="WooCommerce order ID.")]) -> dict[str, Any]:
        """Full details of one order: items, addresses, shipping, refunds and order notes."""
        order, notes = await asyncio.gather(
            call(woo.get(f"/orders/{order_id}")),
            call(woo.get(f"/orders/{order_id}/notes")),
        )
        return order_detail(order, notes)

    @server.tool(title="Sales report", annotations=READ)
    async def sales_report(
        days: Annotated[int, Field(ge=1, le=366, description="Length of the period, ending now.")] = 30,
        top: Annotated[int, Field(ge=1, le=50, description="How many best-selling products to list.")] = 5,
    ) -> dict[str, Any]:
        """Revenue, refunds, order count, average order value, best sellers and daily totals for a period."""
        end = datetime.now(UTC)
        orders = await call(woo.get_all("/orders", limit=5000, status="any", after=_since(days), dates_are_gmt="true"))
        report = analytics.sales_report(orders, (end - timedelta(days=days)).date(), end.date(), top)
        if len(orders) >= 5000:
            report["note"] = "Only the newest 5000 orders were counted. Use a shorter period for exact totals."
        return report

    # ----- write tools (opt-in) --------------------------------------------
    if settings.allow_writes:

        @server.tool(title="Update stock", annotations=WRITE)
        async def update_stock(
            product_id: Annotated[int, Field(description="Product ID (the parent for a variation).")],
            quantity: Annotated[int, Field(ge=0, le=1_000_000, description="New stock quantity.")],
            variation_id: Annotated[int | None, Field(description="Variation ID, for a variable product.")] = None,
        ) -> dict[str, Any]:
            """Set the stock quantity of a product or variation. Turns on stock management for it."""
            path = f"/products/{product_id}" + (f"/variations/{variation_id}" if variation_id else "")
            before = await call(woo.get(path))
            after = await call(woo.put(path, {"manage_stock": True, "stock_quantity": quantity}))
            return {
                "product_id": product_id,
                "variation_id": variation_id,
                "stock_before": before.get("stock_quantity"),
                "stock_after": after.get("stock_quantity"),
                "stock_status": after.get("stock_status"),
            }

        @server.tool(title="Update order status", annotations=WRITE)
        async def update_order_status(
            order_id: int,
            status: Annotated[
                Literal["pending", "processing", "on-hold", "completed", "cancelled"],
                Field(description="New status. Refunds are not done here: use the store admin."),
            ],
        ) -> dict[str, Any]:
            """Change an order's status, e.g. mark it completed once shipped. WooCommerce may email the customer."""
            before = await call(woo.get(f"/orders/{order_id}"))
            after = await call(woo.put(f"/orders/{order_id}", {"status": status}))
            return {"order_id": order_id, "status_before": before.get("status"), "status_after": after.get("status")}

        @server.tool(
            title="Add order note",
            annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True),
        )
        async def add_order_note(
            order_id: int,
            note: Annotated[str, Field(min_length=1, max_length=2000)],
            notify_customer: Annotated[bool, Field(description="True emails the note to the customer.")] = False,
        ) -> dict[str, Any]:
            """Add a note to an order: private (staff only) by default, or sent to the customer."""
            created = await call(
                woo.post(f"/orders/{order_id}/notes", {"note": note, "customer_note": notify_customer})
            )
            return {"order_id": order_id, "note_id": created.get("id"), "sent_to_customer": notify_customer}

    # ----- prompts ------------------------------------------------------------
    @server.prompt(title="Daily store briefing")
    def daily_briefing() -> str:
        """A morning summary of sales, orders that need attention and stock to reorder."""
        return (
            "Give me a short morning briefing for my WooCommerce store. Use the tools to check: "
            "sales for the last day and the last 7 days (with the best sellers), orders that are "
            "'processing' or 'on-hold' and need action, and products that are out of stock or low "
            "(threshold 5). End with up to three concrete actions for today."
        )

    return server
