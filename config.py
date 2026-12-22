"""Centralized configuration for AEO Radar.

Reads all configuration exclusively from environment variables (loaded via
.env in local development). Nothing here ever hardcodes a credential, and
nothing here prints or logs secret values. Missing API keys are expected
and must not cause the application to crash -- callers should check the
`is_configured` flags before attempting to use a given provider.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

try:
    # Loading .env is optional: the app must still run if python-dotenv
    # is unavailable or no .env file exists (e.g. in a deployed environment
    # where variables are injected directly).
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def _get_int(name: str, default: int) -> int:
    """Parse an environment variable as an int, falling back to a default
    on missing or malformed values rather than raising at import time.
    """
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Immutable snapshot of application configuration."""

    gemini_api_key: str | None
    openai_api_key: str | None
    anthropic_api_key: str | None
    firecrawl_api_key: str | None
    gemini_model: str
    openai_model: str
    anthropic_model: str
    request_timeout: int
    openai_search_model: str = "gpt-5-search-api"

    aerolink_api_key: str | None = None
    aerolink_openai_model: str | None = None
    aerolink_anthropic_model: str | None = None

    @property
    def gemini_configured(self) -> bool:
        """Whether a Gemini API key is present (does not verify validity)."""
        return bool(self.gemini_api_key)

    @property
    def openai_configured(self) -> bool:
        """Whether a real OpenAI API key is present (does not verify validity)."""
        return self.aerolink_openai_configured or bool(self.openai_api_key)

    @property
    def anthropic_configured(self) -> bool:
        """Whether a real Anthropic API key is present (does not verify validity)."""
        return self.aerolink_anthropic_configured or bool(self.anthropic_api_key)

    @property
    def aerolink_openai_configured(self) -> bool:
        return bool(self.aerolink_api_key and self.aerolink_openai_model)

    @property
    def aerolink_anthropic_configured(self) -> bool:
        return bool(self.aerolink_api_key and self.aerolink_anthropic_model)

    @property
    def firecrawl_configured(self) -> bool:
        """Whether a Firecrawl API key is present (does not verify validity)."""
        return bool(self.firecrawl_api_key)


def load_settings() -> Settings:
    """Load configuration fresh from the current environment.

    Called explicitly (rather than evaluated once at import time) so that
    tests can mutate environment variables and reload settings without
    reimporting the module.
    """
    return Settings(
        aerolink_api_key=os.getenv("AEROLINK_API_KEY") or None,
        aerolink_openai_model=os.getenv("AEROLINK_OPENAI_MODEL") or None,
        aerolink_anthropic_model=os.getenv("AEROLINK_ANTHROPIC_MODEL") or None,
        gemini_api_key=os.getenv("GEMINI_API_KEY") or None,
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
        firecrawl_api_key=os.getenv("FIRECRAWL_API_KEY") or None,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.6-flash"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001"),
        openai_search_model=os.getenv("OPENAI_SEARCH_MODEL", "gpt-5-search-api"),
        request_timeout=_get_int("REQUEST_TIMEOUT", 30),
    )


settings = load_settings()
