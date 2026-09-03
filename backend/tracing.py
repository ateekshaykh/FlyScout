"""
Optional Langfuse tracing for the OpenAI Agents SDK.

Uses the OpenInference OpenTelemetry instrumentation for `agents`, which
auto-captures agent runs, tool calls, and handoffs as OTel spans and exports
them to Langfuse - no per-call code needed once instrumented.

Tracing is opt-in: if LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY aren't set,
setup_tracing() logs that it's skipping and the app runs exactly as before.

Note: the Langfuse cookbook examples call `nest_asyncio.apply()` because
they run inside Jupyter, which already has its own event loop that clashes
with asyncio.run(). That doesn't apply here - uvicorn owns the one event
loop and we never call asyncio.run() ourselves - so it's deliberately
omitted.
"""

import logging
import os

logger = logging.getLogger("flight-assistant")

_langfuse_client = None  # set only if tracing actually got enabled


def setup_tracing() -> None:
    """Call once at app startup, before any Agent/Runner is used."""
    global _langfuse_client

    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        logger.info("Langfuse keys not set - tracing disabled.")
        return

    from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor

    OpenAIAgentsInstrumentor().instrument()

    from langfuse import get_client

    client = get_client()
    if client.auth_check():
        logger.info("Langfuse tracing enabled (auth OK).")
    else:
        logger.warning(
            "Langfuse instrumentation is on, but auth_check() failed - "
            "check LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_BASE_URL."
        )
    _langfuse_client = client


def flush_tracing() -> None:
    """Call once at app shutdown so buffered spans aren't lost."""
    if _langfuse_client is not None:
        _langfuse_client.flush()
