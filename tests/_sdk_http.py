"""The HTTP library a provider SDK build uses, for test transports.

From late 2026 the OpenAI and Anthropic SDKs moved from ``httpx`` to
``httpx2`` and reject ``httpx`` clients; older builds need ``httpx``. Tests
that hand an SDK a mock transport must use the same library as that SDK.
"""
import importlib

import httpx


def http_for(sdk):
    try:
        base = importlib.import_module(f"{sdk.__name__}._base_client")
    except ImportError:
        return httpx
    return getattr(base, "httpx2", None) or httpx
