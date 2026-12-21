from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from mcp import Client

from woo_mcp.client import WooClient
from woo_mcp.config import Settings
from woo_mcp.demo import DEMO_URL, DemoStore
from woo_mcp.server import build_server


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def store() -> DemoStore:
    return DemoStore()


def make_server(store: DemoStore, allow_writes: bool = False):
    settings = Settings(store_url=DEMO_URL, demo=True, allow_writes=allow_writes)
    return build_server(settings, WooClient(settings, transport=store.transport))


@pytest.fixture
async def client(store: DemoStore) -> AsyncIterator[Client]:
    async with Client(make_server(store)) as c:
        yield c


@pytest.fixture
async def write_client(store: DemoStore) -> AsyncIterator[Client]:
    async with Client(make_server(store, allow_writes=True)) as c:
        yield c
