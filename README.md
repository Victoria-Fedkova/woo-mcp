# WooCommerce MCP Server

[![tests](https://github.com/Victoria-Fedkova/woo-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/Victoria-Fedkova/woo-mcp/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![mypy](https://img.shields.io/badge/mypy-strict-blue)
![license](https://img.shields.io/badge/license-MIT-green)

![WooCommerce MCP Server](docs/cover.png)

Talk to your WooCommerce store from Claude, Cursor or any other AI assistant that supports the
[Model Context Protocol](https://modelcontextprotocol.io).

> "What sold best this week, and what do I need to reorder?"
>
> "Show me Emma Fischer's last orders and add a note that her parcel was re-sent."
>
> "Give me my morning briefing."

The server connects to the official WooCommerce REST API and gives the assistant a small set of
well-described tools for products, stock, orders and sales. It is **read-only by default**, and the
three tools that change anything have to be switched on explicitly.

## Features

- **10 tools**: store overview, product search, product details with variations, low-stock report,
  order list with filters, order details with notes, sales report, and (opt-in) stock updates,
  order status changes and order notes
- **Sales analytics** computed from orders: gross and net revenue, refunds, average order value,
  unique customers, best sellers and daily totals for any period
- **Variable products** handled properly: the low-stock report checks every variation
- **Compact answers**: raw WooCommerce JSON is trimmed to the fields that matter, so responses are
  fast, cheap and leave room in the AI's context window
- **Safe by design**: read-only unless `WOO_ALLOW_WRITES=true`, works with a read-only API key,
  clear error messages instead of stack traces, credentials never appear in logs
- **Works on any store**: HTTP Basic auth over HTTPS, and OAuth 1.0a request signing for
  stores without HTTPS (typical for local test sites), checked against WooCommerce's own algorithm
- **Demo mode**: a built-in fake store with 12 products and 120 orders lets anyone try it in a minute,
  no WordPress needed
- **Docker test store**: one script starts a real WordPress + WooCommerce with the same demo data
- **Tested**: 37 automated tests run in GitHub Actions; one more runs against a real store on demand

## Tools

| Tool | What it does | Changes data |
| --- | --- | --- |
| `store_overview` | Currency, number of products, categories, orders by status | no |
| `search_products` | Search by name or SKU, filter by category or stock status, sort by best sellers | no |
| `get_product` | One product with price, stock, attributes and all variations | no |
| `low_stock_report` | Products and variations that are out of stock or below a threshold | no |
| `list_orders` | Orders filtered by status, last N days, customer name/email or product | no |
| `get_order` | One order with items, addresses, shipping, refunds and order notes | no |
| `sales_report` | Revenue, refunds, AOV, best sellers and daily totals for the last N days | no |
| `update_stock` | Set stock of a product or variation | yes, opt-in |
| `update_order_status` | e.g. mark an order completed once shipped | yes, opt-in |
| `add_order_note` | Private note, or a note emailed to the customer | yes, opt-in |

There is also a `daily_briefing` prompt: a morning summary of sales, orders that need attention and
stock to reorder.

## Quick start (demo store, no WordPress needed)

```bash
git clone https://github.com/Victoria-Fedkova/woo-mcp.git
cd woo-mcp
python -m venv .venv && source .venv/bin/activate
pip install -e .
woo-mcp --demo        # starts the server on stdio; Ctrl+C to stop
```

### Claude Desktop

Add this to `claude_desktop_config.json` (Settings > Developer > Edit Config), using the full path to
the `woo-mcp` command inside your virtual environment:

```json
{
  "mcpServers": {
    "woocommerce": {
      "command": "/path/to/woo-mcp/.venv/bin/woo-mcp",
      "args": ["--demo"]
    }
  }
}
```

Restart Claude Desktop and ask: *"Give me my morning briefing for the store."*

### Claude Code

```bash
claude mcp add woocommerce -- /path/to/woo-mcp/.venv/bin/woo-mcp --demo
```

## Connect your own store

1. In WordPress go to **WooCommerce > Settings > Advanced > REST API > Add key**.
   Choose **Read** permission (or **Read/Write** if you will enable write tools).
2. Copy the consumer key and secret into the MCP config instead of `--demo`:

```json
{
  "mcpServers": {
    "woocommerce": {
      "command": "/path/to/woo-mcp/.venv/bin/woo-mcp",
      "env": {
        "WOO_URL": "https://your-store.com",
        "WOO_CONSUMER_KEY": "ck_...",
        "WOO_CONSUMER_SECRET": "cs_..."
      }
    }
  }
}
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `WOO_URL` | | Store address, e.g. `https://shop.example.com` |
| `WOO_CONSUMER_KEY` / `WOO_CONSUMER_SECRET` | | REST API key |
| `WOO_ALLOW_WRITES` | `false` | `true` adds `update_stock`, `update_order_status`, `add_order_note` |
| `WOO_DEMO` | `false` | `true` uses the built-in demo store (same as `--demo`) |
| `WOO_TIMEOUT` | `20` | Seconds to wait for the store |
| `WOO_VERIFY_SSL` | `true` | Set `false` only for a local store with a self-signed certificate |

The variables can also go in a `.env` file in the working directory (see `.env.example`).
`woo-mcp --http --port 8000` serves Streamable HTTP instead of stdio, on `127.0.0.1` by default.
The HTTP endpoint has no authentication of its own, so binding it to another address is refused
unless you pass `--allow-remote`; do that only behind a reverse proxy that authenticates callers.

## A real test store in Docker

```bash
./dev/setup-store.sh
```

This starts WordPress, MariaDB and the latest WooCommerce at http://localhost:8080 (admin / admin),
loads the demo catalog and 120 back-dated orders, creates an API key and prints the `WOO_*` values
to use. Remove it with `docker compose -f dev/docker-compose.yml down -v`.

## Development

```bash
pip install -e ".[dev]"
pytest                                  # 40 tests, no network
WOO_LIVE_TEST=1 pytest -m live          # against the store in .env
ruff check . && ruff format --check .
mypy                                    # strict mode
```

How it fits together:

```
src/woo_mcp/
  server.py      MCP tools and prompt (official MCP Python SDK)
  client.py      async WooCommerce REST client: pagination, errors, timeouts
  auth.py        Basic auth over HTTPS, OAuth 1.0a signing over HTTP
  analytics.py   sales report and low-stock rules (pure functions)
  formatting.py  trims raw API objects to compact records
  demo.py        fake store that speaks the same REST API (an httpx transport)
dev/             Docker test store and seeding script
```

The demo store is plugged in as an HTTP transport, so demo mode and the tests run exactly the same
code path as a live store, including query parameters, pagination headers and error codes.

## License

MIT
