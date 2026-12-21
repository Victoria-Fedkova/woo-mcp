"""Settings, read from environment variables (and an optional .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

TRUE_VALUES = {"1", "true", "yes", "on"}


def _load_dotenv(path: Path) -> None:
    """Tiny .env reader: KEY=VALUE lines, no overrides of variables already set."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


class ConfigError(ValueError):
    """Raised when the server cannot start with the given settings."""


@dataclass(frozen=True)
class Settings:
    store_url: str = ""
    consumer_key: str = ""
    consumer_secret: str = ""
    demo: bool = False
    allow_writes: bool = False
    timeout: float = 20.0
    verify_ssl: bool = True

    @property
    def api_base(self) -> str:
        return self.store_url.rstrip("/") + "/wp-json/wc/v3"

    @classmethod
    def from_env(cls, env_file: str | Path | None = ".env") -> Settings:
        if env_file:
            _load_dotenv(Path(env_file))
        env = os.environ
        settings = cls(
            store_url=env.get("WOO_URL", "").strip(),
            consumer_key=env.get("WOO_CONSUMER_KEY", "").strip(),
            consumer_secret=env.get("WOO_CONSUMER_SECRET", "").strip(),
            demo=env.get("WOO_DEMO", "").lower() in TRUE_VALUES,
            allow_writes=env.get("WOO_ALLOW_WRITES", "").lower() in TRUE_VALUES,
            timeout=float(env.get("WOO_TIMEOUT", "20")),
            verify_ssl=env.get("WOO_VERIFY_SSL", "true").lower() in TRUE_VALUES,
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.demo:
            return
        missing = [
            name
            for name, value in (
                ("WOO_URL", self.store_url),
                ("WOO_CONSUMER_KEY", self.consumer_key),
                ("WOO_CONSUMER_SECRET", self.consumer_secret),
            )
            if not value
        ]
        if missing:
            raise ConfigError(
                "Missing " + ", ".join(missing) + ". Set them, or set WOO_DEMO=true to try the built-in demo store."
            )
        if not self.store_url.startswith(("http://", "https://")):
            raise ConfigError("WOO_URL must start with http:// or https://")
