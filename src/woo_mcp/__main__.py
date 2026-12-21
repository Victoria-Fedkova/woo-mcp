"""Command line entry point: `woo-mcp` (stdio) or `woo-mcp --http`."""

from __future__ import annotations

import argparse
import sys

from .config import ConfigError, Settings
from .server import build_server


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="woo-mcp", description="MCP server for a WooCommerce store.")
    parser.add_argument("--demo", action="store_true", help="use the built-in demo store (no credentials needed)")
    parser.add_argument("--http", action="store_true", help="serve Streamable HTTP instead of stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.demo:
        import os

        os.environ["WOO_DEMO"] = "true"
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"woo-mcp: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    server = build_server(settings)
    if args.http:
        server.run("streamable-http", host=args.host, port=args.port)
    else:
        server.run()


if __name__ == "__main__":
    main()
