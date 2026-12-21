import httpx

from woo_mcp.auth import WooOAuth1, build_auth, oauth1_signature

# Computed with a PHP copy of WC_REST_Authentication::check_oauth_signature (WooCommerce 11.4).
EXPECTED = "O1GA9wlXKg+sP5/h4F5I4L/cZpoxKG7WIlozcEcXsWA="
PARAMS = [
    ("status", "processing,completed"),
    ("per_page", "5"),
    ("search", "Ann Lee"),
    ("oauth_consumer_key", "ck_test"),
    ("oauth_nonce", "abc123"),
    ("oauth_signature_method", "HMAC-SHA256"),
    ("oauth_timestamp", "1700000000"),
]


def test_signature_matches_woocommerce_reference():
    assert oauth1_signature("GET", "http://shop.local/wp-json/wc/v3/orders", PARAMS, "cs_secret") == EXPECTED


def test_oauth_flow_signs_the_actual_request():
    auth = WooOAuth1("ck_test", "cs_secret", clock=lambda: 1700000000, nonce=lambda: "abc123")
    request = httpx.Request(
        "GET",
        "http://shop.local/wp-json/wc/v3/orders",
        params={"status": "processing,completed", "per_page": 5, "search": "Ann Lee"},
    )
    signed = next(auth.auth_flow(request))
    params = signed.url.params
    assert params["oauth_signature"] == EXPECTED
    assert params["oauth_consumer_key"] == "ck_test"
    assert params["search"] == "Ann Lee"
    assert "authorization" not in signed.headers


def test_https_uses_basic_auth_and_http_uses_oauth():
    assert isinstance(build_auth("https://shop.example", "ck", "cs"), httpx.BasicAuth)
    assert isinstance(build_auth("http://localhost:8080", "ck", "cs"), WooOAuth1)
