"""Smoke test against a real WooCommerce store. Skipped unless WOO_LIVE_TEST=1.

./dev/setup-store.sh   # then put the printed WOO_* values in .env
WOO_LIVE_TEST=1 pytest -m live
"""

import json
import os

import pytest
from mcp import Client

from woo_mcp.config import Settings
from woo_mcp.server import build_server

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("WOO_LIVE_TEST") != "1", reason="set WOO_LIVE_TEST=1 to run against a store"),
]


async def test_read_tools_against_live_store():
    settings = Settings.from_env()
    assert not settings.demo
    async with Client(build_server(settings)) as c:
        for name, args in [
            ("store_overview", {}),
            ("search_products", {"limit": 3}),
            ("low_stock_report", {}),
            ("list_orders", {"limit": 3}),
            ("sales_report", {"days": 30}),
        ]:
            result = await c.call_tool(name, args)
            assert not result.is_error, f"{name}: {result.content[0].text}"
            assert json.loads(result.content[0].text)
