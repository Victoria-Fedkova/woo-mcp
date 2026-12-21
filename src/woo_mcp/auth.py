"""Authentication for the WooCommerce REST API.

WooCommerce accepts HTTP Basic auth (consumer key + secret) only over HTTPS.
Over plain HTTP, which is common for local test stores, it requires a
one-legged OAuth 1.0a signature instead. Both are implemented here as httpx
auth flows, so the rest of the code does not care which one is in use.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections.abc import Callable, Generator
from urllib.parse import quote

import httpx


def _enc(value: str) -> str:
    """RFC 3986 percent-encoding, as OAuth 1.0a requires."""
    return quote(str(value), safe="~-._")


def oauth1_signature(
    method: str,
    base_url: str,
    params: list[tuple[str, str]],
    consumer_secret: str,
) -> str:
    """HMAC-SHA256 signature over the request, the way WooCommerce verifies it."""
    normalized = sorted((_enc(k), _enc(v)) for k, v in params)
    param_string = "&".join(f"{k}={v}" for k, v in normalized)
    base_string = "&".join([method.upper(), _enc(base_url), _enc(param_string)])
    digest = hmac.new(f"{consumer_secret}&".encode(), base_string.encode(), hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


class WooOAuth1(httpx.Auth):
    """Signs each request with one-legged OAuth 1.0a (for stores without HTTPS)."""

    def __init__(
        self,
        consumer_key: str,
        consumer_secret: str,
        *,
        clock: Callable[[], float] = time.time,
        nonce: Callable[[], str] = lambda: secrets.token_hex(16),
    ) -> None:
        self.consumer_key = consumer_key
        self.consumer_secret = consumer_secret
        self._clock = clock
        self._nonce = nonce

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        oauth = {
            "oauth_consumer_key": self.consumer_key,
            "oauth_nonce": self._nonce(),
            "oauth_signature_method": "HMAC-SHA256",
            "oauth_timestamp": str(int(self._clock())),
        }
        params = list(request.url.params.multi_items()) + list(oauth.items())
        base_url = str(request.url.copy_with(query=None, fragment=None))
        oauth["oauth_signature"] = oauth1_signature(request.method, base_url, params, self.consumer_secret)
        request.url = request.url.copy_merge_params(oauth)
        yield request


def build_auth(store_url: str, consumer_key: str, consumer_secret: str) -> httpx.Auth:
    if store_url.lower().startswith("https://"):
        return httpx.BasicAuth(consumer_key, consumer_secret)
    return WooOAuth1(consumer_key, consumer_secret)
