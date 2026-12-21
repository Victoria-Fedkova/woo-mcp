"""A small async client for the WooCommerce REST API (wc/v3)."""

from __future__ import annotations

from typing import Any

import httpx

from .auth import build_auth
from .config import Settings

PAGE_SIZE = 100


class WooError(Exception):
    """A WooCommerce API error, with a message that is safe to show to the AI and the user."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _explain(response: httpx.Response) -> str:
    try:
        body = response.json()
        detail = body.get("message") or body.get("code") or ""
    except ValueError:
        detail = ""
    status = response.status_code
    hints = {
        401: "Authentication failed: check WOO_CONSUMER_KEY and WOO_CONSUMER_SECRET.",
        403: "The API key has no permission for this (read-only key used for a write?).",
        404: "Not found.",
        429: "The store is rate limiting requests. Try again in a minute.",
    }
    hint = hints.get(status, "The store returned an error." if status >= 500 else "Request rejected.")
    return f"{hint} (HTTP {status}{': ' + detail if detail else ''})"


class WooClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self._http = httpx.AsyncClient(
            base_url=settings.api_base,
            auth=None
            if settings.demo
            else build_auth(settings.store_url, settings.consumer_key, settings.consumer_secret),
            timeout=settings.timeout,
            verify=settings.verify_ssl,
            transport=transport,
            headers={"User-Agent": "woo-mcp/0.1", "Accept": "application/json"},
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> httpx.Response:
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        try:
            response = await self._http.request(method, path, params=clean, json=json)
        except httpx.TimeoutException as exc:
            raise WooError("The store did not answer in time. Try again or raise WOO_TIMEOUT.") from exc
        except httpx.HTTPError as exc:
            raise WooError(f"Could not reach the store: {exc.__class__.__name__}.") from exc
        if response.status_code >= 400:
            raise WooError(_explain(response), response.status_code)
        return response

    async def get(self, path: str, **params: Any) -> Any:
        return (await self.request("GET", path, params)).json()

    async def get_page(self, path: str, **params: Any) -> tuple[list[dict[str, Any]], int]:
        """One page of a list endpoint, plus the total count WooCommerce reports."""
        response = await self.request("GET", path, params)
        total = int(response.headers.get("X-WP-Total", "0") or 0)
        return response.json(), total

    async def get_all(self, path: str, limit: int = 1000, **params: Any) -> list[dict[str, Any]]:
        """Walk the pages of a list endpoint, stopping at `limit` items."""
        items: list[dict[str, Any]] = []
        page = 1
        while len(items) < limit:
            response = await self.request("GET", path, {**params, "per_page": PAGE_SIZE, "page": page})
            batch = response.json()
            items.extend(batch)
            total_pages = int(response.headers.get("X-WP-TotalPages", "1") or 1)
            if not batch or page >= total_pages:
                break
            page += 1
        return items[:limit]

    async def put(self, path: str, json: dict[str, Any]) -> Any:
        return (await self.request("PUT", path, json=json)).json()

    async def post(self, path: str, json: dict[str, Any]) -> Any:
        return (await self.request("POST", path, json=json)).json()
