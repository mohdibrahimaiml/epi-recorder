"""The consent page's CSP must let its buttons reach where they lead.

Browsers apply `form-action` to the redirect that answers a form submission, so
`form-action 'self'` alone made Chrome block the 303 from /oauth/approve to the
client's redirect URI: the Approve button did nothing for claude.ai users. The
sign-in form has the same problem with its redirect to the identity provider.
"""

from __future__ import annotations

import re

import pytest

pytest.importorskip("starlette")
pytest.importorskip("httpx")

from starlette.testclient import TestClient  # noqa: E402

CLAUDE_REDIRECT = "https://claude.ai/api/mcp/auth_callback"


@pytest.fixture
def client(monkeypatch, tmp_path):
    from epi_mcp.http import build_app

    monkeypatch.setenv("EPI_OAUTH_SECRET", "s" * 40)
    monkeypatch.setenv("EPI_MCP_PUBLIC_URL", "https://epi-mcp.example")
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    for name in ("EPI_IDP_ISSUER", "EPI_IDP_CLIENT_ID", "EPI_IDP_CLIENT_SECRET", "EPI_IDP_NAME"):
        monkeypatch.delenv(name, raising=False)
    return TestClient(build_app(), raise_server_exceptions=False)


def _form_action(client, redirect_uri: str = CLAUDE_REDIRECT) -> list[str]:
    reg = client.post("/oauth/register", json={"redirect_uris": [redirect_uri]})
    client_id = reg.json()["client_id"]
    page = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": "st",
            "code_challenge": "x" * 43,
            "code_challenge_method": "S256",
        },
    )
    assert page.status_code == 200
    csp = page.headers["content-security-policy"]
    match = re.search(r"form-action ([^;]+)", csp)
    assert match, csp
    assert "frame-ancestors 'none'" in csp
    return match.group(1).split()


def test_approve_may_redirect_to_the_registered_client(client):
    sources = _form_action(client)
    assert sources[0] == "'self'"
    assert "https://claude.ai" in sources
    assert not any("github" in s for s in sources)


def test_github_sign_in_may_redirect_to_github(client, monkeypatch):
    monkeypatch.setenv("EPI_IDP_ISSUER", "github")
    monkeypatch.setenv("EPI_IDP_CLIENT_ID", "cid")
    monkeypatch.setenv("EPI_IDP_CLIENT_SECRET", "csecret")
    sources = _form_action(client)
    assert {"'self'", "https://claude.ai", "https://github.com"} <= set(sources)


def test_only_the_origin_is_added_and_odd_uris_add_nothing(client):
    assert _form_action(client, "https://chatgpt.com/connector_platform_oauth_redirect?x=1") == [
        "'self'", "https://chatgpt.com",
    ]
    assert _form_action(client, "myapp://callback") == ["'self'"]
