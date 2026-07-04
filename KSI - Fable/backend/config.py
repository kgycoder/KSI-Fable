"""
KSI backend configuration.

API keys are NEVER read from disk by default — the UI sends them per
session over the WebSocket connection and they are kept in memory only.
A .env file is supported as a convenience for local/dev use (e.g. you don't
want to retype the key every time you restart the server), but it is not
required.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


@dataclass
class Settings:
    host: str = os.getenv("KSI_HOST", "127.0.0.1")
    port: int = int(os.getenv("KSI_PORT", "8000"))

    # Optional fallback keys — only used if the client doesn't supply its own
    # key over the WebSocket "config" message. Leave unset to force the UI
    # to provide a key every session.
    gemini_api_key: str | None = os.getenv("GEMINI_API_KEY")
    groq_api_key: str | None = os.getenv("GROQ_API_KEY")

    default_gemini_model: str = os.getenv("KSI_GEMINI_MODEL", "gemini-2.5-flash")
    default_groq_model: str = os.getenv("KSI_GROQ_MODEL", "llama-3.3-70b-versatile")

    max_agent_steps: int = int(os.getenv("KSI_MAX_STEPS", "8"))
    tool_timeout_seconds: float = float(os.getenv("KSI_TOOL_TIMEOUT", "8"))
    tavily_api_key: str | None = os.getenv("TAVILY_API_KEY")
    searxng_url: str = os.getenv("SEARXNG_URL", "https://searx.be")


settings = Settings()