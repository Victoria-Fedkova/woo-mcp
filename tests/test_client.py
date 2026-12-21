import httpx
import pytest

from woo_mcp.client import WooClient, WooError
from woo_mcp.config import Settings

pytestmark = pytest.mark.anyio

SETTINGS = Settings(store_url="https://shop.example", consumer_key="ck", consumer_secret="cs")


def client_with(handler) -> WooClient:
    return WooClient(SETTINGS, transport=httpx.MockTransport(handler))


async def test_get_all_walks_pages_and_respects_limit():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        seen.append(page)
        items = [{"id": (page - 1) * 100 + i} for i in range(100 if page < 3 else 20)]
        return httpx.Response(200, json=items, headers={"X-WP-Total": "220", "X-WP-TotalPages": "3"})

    woo = client_with(handler)
    assert len(await woo.get_all("/orders")) == 220
    assert seen == [1, 2, 3]
    seen.clear()
    assert len(await woo.get_all("/orders", limit=150)) == 150
    assert seen == [1, 2]


async def test_empty_params_are_not_sent_and_basic_auth_is_used():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = request.url
        captured["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json=[], headers={"X-WP-Total": "0"})

    await client_with(handler).get_page("/products", search="", category=None, per_page=5)
    assert dict(captured["url"].params) == {"per_page": "5"}
    assert captured["auth"].startswith("Basic ")


@pytest.mark.parametrize(
    ("status", "text"),
    [(401, "Authentication failed"), (403, "no permission"), (404, "Not found"), (500, "store returned an error")],
)
async def test_http_errors_become_readable_messages(status, text):
    woo = client_with(lambda r: httpx.Response(status, json={"code": "x", "message": "Detail from Woo"}))
    with pytest.raises(WooError, match=text) as err:
        await woo.get("/products/1")
    assert "Detail from Woo" in str(err.value)
    assert err.value.status == status


async def test_network_problems_are_reported_without_internals():
    def boom(request):
        raise httpx.ConnectError("secret-host.internal refused")

    with pytest.raises(WooError, match="Could not reach the store: ConnectError") as err:
        await client_with(boom).get("/products")
    assert "secret-host" not in str(err.value)
