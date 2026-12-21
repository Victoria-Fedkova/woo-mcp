import json

import pytest
from conftest import make_server
from mcp import Client

pytestmark = pytest.mark.anyio

WRITE_TOOLS = {"update_stock", "update_order_status", "add_order_note"}
READ_TOOLS = {
    "store_overview",
    "search_products",
    "get_product",
    "low_stock_report",
    "list_orders",
    "get_order",
    "sales_report",
}


async def call(client, name, **args):
    result = await client.call_tool(name, args)
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


async def test_read_only_by_default(client):
    tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == READ_TOOLS
    assert all(t.annotations.read_only_hint for t in tools.values())


async def test_write_tools_only_when_enabled(write_client):
    tools = {t.name: t for t in (await write_client.list_tools()).tools}
    assert set(tools) == READ_TOOLS | WRITE_TOOLS
    assert all(tools[name].annotations.read_only_hint is False for name in WRITE_TOOLS)


async def test_tool_schemas_have_descriptions_and_limits(client):
    tools = {t.name: t for t in (await client.list_tools()).tools}
    limit = tools["search_products"].input_schema["properties"]["limit"]
    assert limit["maximum"] == 100
    assert "SKU" in tools["search_products"].input_schema["properties"]["query"]["description"]


async def test_store_overview(client):
    data = await call(client, "store_overview")
    assert data["currency"] == "USD"
    assert data["products"] == 12
    assert data["mode"] == "demo"
    assert data["writes_enabled"] is False
    assert sum(data["orders_by_status"].values()) == 120


async def test_search_by_name_category_and_stock(client):
    assert [p["sku"] for p in (await call(client, "search_products", query="kenya"))["products"]] == ["COF-KEN-250"]
    coffee = await call(client, "search_products", category="coffee")
    assert coffee["total_matches"] == 5
    assert all(p["categories"] == ["Coffee"] for p in coffee["products"])
    out = await call(client, "search_products", stock_status="outofstock")
    assert [p["name"] for p in out["products"]] == ["Decaf Brazil, 250 g"]


async def test_bestsellers_are_sorted(client):
    products = (await call(client, "search_products", sort="bestsellers", limit=5))["products"]
    sales = [p["total_sales"] for p in products]
    assert sales == sorted(sales, reverse=True)


async def test_unknown_category_is_a_clear_error(client):
    result = await client.call_tool("search_products", {"category": "Furniture"})
    assert result.is_error
    assert "No product category matches 'Furniture'" in result.content[0].text


async def test_category_partial_match_and_ambiguity(client):
    coffee = await call(client, "search_products", category="coff")  # one partial match: used
    assert coffee["total_matches"] > 0
    result = await client.call_tool("search_products", {"category": "r"})  # Brewing gear, Merch
    assert result.is_error
    assert "Several categories match 'r'" in result.content[0].text


async def test_trimmed_product_has_no_raw_api_noise(client):
    product = await call(client, "get_product", product_id=101)
    assert product["short_description"] == "Ethiopia Yirgacheffe, 250 g. Demo product."
    assert "_links" not in product and "meta_data" not in product


async def test_variable_product_lists_variations(client):
    mug = await call(client, "get_product", product_id=120)
    assert {v["attributes"]["Color"]: v["stock_quantity"] for v in mug["variations"]} == {
        "White": 21,
        "Black": 1,
        "Sage": 0,
    }


async def test_low_stock_report_includes_variations(client):
    report = await call(client, "low_stock_report", threshold=3)
    names = [i["name"] for i in report["items"]]
    assert names[:2] == ["Ceramic Mug (Sage)", "Decaf Brazil, 250 g"]  # out of stock first
    assert "Ceramic Mug (Black)" in names and "Kenya AA, 250 g" in names
    assert "Colombia Huila, 250 g" not in names  # 7 units
    assert report["out_of_stock"] == 2


async def test_list_orders_filters(client, store):
    processing = await call(client, "list_orders", status="processing", limit=100)
    assert processing["total_matches"] == sum(1 for o in store.orders.values() if o["status"] == "processing")
    dates = [o["date"] for o in processing["orders"]]
    assert dates == sorted(dates, reverse=True)
    emma = await call(client, "list_orders", customer="emma.fischer@example.com")
    assert emma["orders"] and all(o["customer"] == "Emma Fischer" for o in emma["orders"])
    recent = await call(client, "list_orders", days=3, limit=100)
    assert recent["total_matches"] < processing["total_matches"] + 120
    with_grinder = await call(client, "list_orders", product_id=109, limit=100)
    assert all(109 in [i["product_id"] for i in store.orders[o["id"]]["line_items"]] for o in with_grinder["orders"])


async def test_get_order_with_notes(client):
    order = await call(client, "get_order", order_id=1001)
    assert order["line_items"] and order["notes"][0]["note"] == "Order created."
    assert order["shipping_address"].endswith("US")


async def test_missing_order_is_an_error_not_a_crash(client):
    result = await client.call_tool("get_order", {"order_id": 999999})
    assert result.is_error and "Not found" in result.content[0].text


async def test_invalid_arguments_are_rejected(client):
    result = await client.call_tool("search_products", {"limit": 500})
    assert result.is_error


async def test_sales_report_matches_store_data(client, store):
    report = await call(client, "sales_report", days=40, top=3)
    paid = [o for o in store.orders.values() if o["status"] in ("processing", "completed", "on-hold")]
    assert report["paid_orders"] == len(paid)
    assert len(report["top_products"]) == 3
    assert float(report["net_revenue"]) <= float(report["gross_revenue"])
    assert sum(d["orders"] for d in report["daily"]) == len(paid)


async def test_update_stock_for_product_and_variation(write_client, store):
    result = await call(write_client, "update_stock", product_id=104, quantity=30)
    assert result == {
        "product_id": 104,
        "variation_id": None,
        "stock_before": 0,
        "stock_after": 30,
        "stock_status": "instock",
    }
    await call(write_client, "update_stock", product_id=120, variation_id=123, quantity=4)
    assert store.variations[120][123]["stock_quantity"] == 4
    report = await call(write_client, "low_stock_report", threshold=3)
    assert "Decaf Brazil, 250 g" not in [i["name"] for i in report["items"]]


async def test_order_status_and_notes(write_client, store):
    pending = next(o for o in store.orders.values() if o["status"] == "processing")
    result = await call(write_client, "update_order_status", order_id=pending["id"], status="completed")
    assert result["status_before"] == "processing" and result["status_after"] == "completed"
    await call(write_client, "add_order_note", order_id=pending["id"], note="Shipped with DHL, tracking 123")
    order = await call(write_client, "get_order", order_id=pending["id"])
    assert order["notes"][0]["note"] == "Shipped with DHL, tracking 123"
    assert order["notes"][0]["to_customer"] is False


async def test_daily_briefing_prompt(client):
    prompts = (await client.list_prompts()).prompts
    assert [p.name for p in prompts] == ["daily_briefing"]
    result = await client.get_prompt("daily_briefing")
    assert "low" in result.messages[0].content.text


async def test_demo_server_builds_from_settings_alone():
    from woo_mcp.config import Settings
    from woo_mcp.server import build_server

    async with Client(build_server(Settings(demo=True))) as c:
        assert (await c.call_tool("store_overview", {})).is_error is False


async def test_each_server_gets_its_own_demo_data(store):
    async with Client(make_server(store, allow_writes=True)) as c:
        await c.call_tool("update_stock", {"product_id": 101, "quantity": 0})
    from woo_mcp.demo import DemoStore

    assert DemoStore().products[101]["stock_quantity"] == 42


async def test_low_stock_report_limits_parallel_requests(store, monkeypatch):
    import anyio
    import httpx

    from woo_mcp import server as server_module
    from woo_mcp.client import WooClient
    from woo_mcp.config import Settings
    from woo_mcp.demo import DEMO_URL
    from woo_mcp.server import build_server

    class Tracking(httpx.AsyncBaseTransport):
        def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
            self.inner, self.active, self.peak = inner, 0, 0

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                await anyio.sleep(0.01)
                return await self.inner.handle_async_request(request)
            finally:
                self.active -= 1

    import copy

    for n in range(1, 7):  # six more variable products, so there is something to run in parallel
        clone = copy.deepcopy(store.products[120])
        clone.update(id=120 + n * 100, name=f"Mug {n}")
        store.products[clone["id"]] = clone
        store.variations[clone["id"]] = copy.deepcopy(store.variations[120])

    monkeypatch.setattr(server_module, "MAX_PARALLEL_REQUESTS", 2)
    transport = Tracking(store.transport)
    settings = Settings(store_url=DEMO_URL, demo=True)
    async with Client(build_server(settings, WooClient(settings, transport=transport))) as c:
        report = await call(c, "low_stock_report", threshold=3)
    assert report["items"] and transport.peak == 2


async def test_period_filters_are_sent_as_gmt(store):
    import httpx

    from woo_mcp.client import WooClient
    from woo_mcp.config import Settings
    from woo_mcp.demo import DEMO_URL
    from woo_mcp.server import build_server

    sent: list[httpx.URL] = []

    class Recording(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            sent.append(request.url)
            return await store.transport.handle_async_request(request)

    settings = Settings(store_url=DEMO_URL, demo=True)
    async with Client(build_server(settings, WooClient(settings, transport=Recording()))) as c:
        await call(c, "list_orders", days=7)
        await call(c, "sales_report", days=7)
    order_calls = [u for u in sent if u.path.endswith("/orders")]
    assert len(order_calls) >= 2
    assert all(u.params.get("dates_are_gmt") == "true" and "after" in u.params for u in order_calls)
