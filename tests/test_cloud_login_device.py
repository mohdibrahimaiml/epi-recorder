"""Device flow for `epi cloud login` with no flags (no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.cloud import app


class FakeDeviceClient:
    instances: list[FakeDeviceClient] = []

    def __init__(self, *args, **kwargs):
        self.calls: list[dict] = []
        self.polls = 0
        FakeDeviceClient.instances.append(self)
        base = kwargs.get("base_url", "")
        self.base = base

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, **kwargs):
        self.calls.append({"method": "POST", "url": url, "json": kwargs.get("json")})
        assert url.endswith("/auth/device/start")
        # The CLI names this computer so the dashboard can list it.
        assert (kwargs.get("json") or {}).get("device_name")

        class R:
            status_code = 201

            def raise_for_status(self):
                pass

            def json(self):
                return {
                    "device_code": "dev_abc123",
                    "user_code": "WDJB-MJHT",
                    "verification_url": "https://cloud.test/auth/device",
                    "interval": 5,
                }

        return R()

    def get(self, url, **kwargs):
        self.calls.append({"method": "GET", "url": url})
        self.polls += 1

        class R:
            status_code = 200
            headers: dict[str, str] = {}

            def __init__(self, polls: int):
                self.polls = polls

            def json(self):
                if self.polls < 2:
                    return {"status": "pending"}
                return {"status": "authorized", "org_id": "org_123", "api_key": "epik_devicekey123"}

        return R(self.polls)


@pytest.fixture()
def home(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    for var in ("EPI_CLOUD_URL", "EPI_CLOUD_ORG", "EPI_CLOUD_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def test_cloud_login_device_flow(home, monkeypatch):
    import time
    import webbrowser

    import httpx

    FakeDeviceClient.instances.clear()
    monkeypatch.setattr(httpx, "Client", FakeDeviceClient)
    monkeypatch.setattr(webbrowser, "open", lambda url: True)
    # Avoid real sleep in the poll loop.
    monkeypatch.setattr(time, "sleep", lambda s: None)

    result = CliRunner().invoke(app, ["login"])
    assert result.exit_code == 0, result.output
    saved = json.loads((home / "cloud.json").read_text())
    assert saved["url"] == "https://cloud.epilabs.org"
    assert saved["org_id"] == "org_123"
    assert saved["api_key"] == "epik_devicekey123"
    assert "WDJB-MJHT" in result.output
    # The secret device code is never printed; only the typed user code is.
    assert "dev_abc123" not in result.output


def test_login_trims_workspace_and_customer_names(home, monkeypatch):
    """A server label with a leading space must not leak into cloud.json."""
    import time
    import webbrowser

    import httpx

    class Spaced(FakeDeviceClient):
        def get(self, url, **kwargs):
            self.calls.append({"method": "GET", "url": url})
            self.polls += 1

            class R:
                status_code = 200
                headers: dict[str, str] = {}

                def json(self):
                    return {
                        "status": "authorized",
                        "org_id": "org_123",
                        "api_key": "epik_devicekey123",
                        "customer_label": "  QA Test Customer  ",
                        "org_name": "  EPI Live Test  ",
                    }

            return R()

    FakeDeviceClient.instances.clear()
    monkeypatch.setattr(httpx, "Client", Spaced)
    monkeypatch.setattr(webbrowser, "open", lambda url: True)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    result = CliRunner().invoke(app, ["login"])
    assert result.exit_code == 0, result.output
    saved = json.loads((home / "cloud.json").read_text())
    assert saved["customer"] == "QA Test Customer"
    assert saved["org_name"] == "EPI Live Test"


def test_cloud_login_device_flow_backs_off_on_429(home, monkeypatch):
    """Poller handles 429 with Retry-After instead of hammering sign-in."""

    import time
    import webbrowser

    import httpx

    seen_waits: list[float] = []

    class Throttled(FakeDeviceClient):
        def get(self, url, **kwargs):
            self.calls.append({"method": "GET", "url": url})
            self.polls += 1

            class R:
                status_code = 429 if self.polls == 1 else 200

                def __init__(self, polls: int):
                    self.polls = polls
                    self.headers = {"retry-after": "7"} if polls == 1 else {}

                def json(self):
                    if self.polls < 3:
                        return {"status": "pending"}
                    return {
                        "status": "authorized",
                        "org_id": "org_123",
                        "api_key": "epik_devicekey123",
                    }

            return R(self.polls)

    Throttled.instances.clear()
    monkeypatch.setattr(httpx, "Client", Throttled)
    monkeypatch.setattr(webbrowser, "open", lambda url: True)
    monkeypatch.setattr(time, "sleep", lambda s: seen_waits.append(s))

    result = CliRunner().invoke(app, ["login"])
    assert result.exit_code == 0, result.output
    assert seen_waits and max(seen_waits) >= 7


def test_warn_if_cli_outdated_matches_current_reports_nothing(capsys):
    """The CLI built here must not warn when min == current (no catch-22)."""
    from epi_core import __version__ as current

    from epi_cli.cloud import _warn_if_cli_outdated, _version_tuple

    assert _version_tuple("1.0.2") < _version_tuple("1.0.10")
    assert not (_version_tuple(current) < _version_tuple(current))
    _warn_if_cli_outdated(current)
    out = capsys.readouterr().out
    assert "too old" not in out.lower() and "pip install" not in out.lower()


def test_warn_if_cli_outdated_tells_exact_pip_command(capsys):
    from epi_cli.cloud import _warn_if_cli_outdated

    _warn_if_cli_outdated("99.0.0")
    out = " ".join(capsys.readouterr().out.split())
    assert "pip install -U epi-recorder" in out


def test_no_forced_ansi_in_windows_cmd():
    """No Console(legacy_windows=False): rich must translate ANSI for cmd.exe."""
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1] / "epi_cli"
    offenders = []
    for path in repo.rglob("*.py"):
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        if "legacy_windows=False" in text:
            offenders.append(path.name)
    assert not offenders, f"forced ANSI in windows cmd: {offenders}"


def test_device_login_hints_while_browser_has_not_authorized(home, monkeypatch):
    """The terminal must not wait in silence when the browser failed.

    Fake clock: pending for 35 s, then authorized. The loop must print the
    "still waiting" nudge once and still complete the login.
    """
    import time as time_mod
    import webbrowser

    import httpx

    ticks = [1000.0]
    monkeypatch.setattr(time_mod, "time", lambda: ticks[0])
    monkeypatch.setattr(time_mod, "sleep", lambda s: ticks.__setitem__(0, ticks[0] + s))

    class PendingThenOk(FakeDeviceClient):
        def get(self, url, **kwargs):
            self.calls.append({"method": "GET", "url": url})
            self.polls += 1
            polls = self.polls

            class R:
                status_code = 200
                headers: dict = {}

                def json(self):
                    if polls < 8:
                        return {"status": "pending"}
                    return {
                        "status": "authorized",
                        "org_id": "org_123",
                        "api_key": "epik_devicekey123",
                    }

            return R()

    PendingThenOk.instances.clear()
    monkeypatch.setattr(httpx, "Client", PendingThenOk)
    monkeypatch.setattr(webbrowser, "open", lambda url: True)

    result = CliRunner().invoke(app, ["login"])
    assert result.exit_code == 0, result.output
    assert "Still waiting for the browser" in result.output
    saved = json.loads((home / "cloud.json").read_text())
    assert saved["org_id"] == "org_123"


def test_relogin_sends_old_key_to_same_cloud_only_and_never_prints_it(home, monkeypatch):
    """Re-login on the same cloud asks the server to retire the old key (full key, never printed)."""
    import time
    import webbrowser

    import httpx

    FakeDeviceClient.instances.clear()
    monkeypatch.setattr(httpx, "Client", FakeDeviceClient)
    monkeypatch.setattr(webbrowser, "open", lambda url: True)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    (home / "cloud.json").write_text(json.dumps(
        {"url": "https://cloud.epilabs.org", "org_id": "org_123", "api_key": "epik_oldkey_SECRET"}
    ))
    result = CliRunner().invoke(app, ["login"])
    assert result.exit_code == 0, result.output
    start = [c for i in FakeDeviceClient.instances for c in i.calls if c["url"].endswith("/auth/device/start")]
    assert start[0]["json"]["replaces_key"] == "epik_oldkey_SECRET"
    assert "epik_oldkey_SECRET" not in result.output
    assert "Type the code and your customer's name at https://cloud.test/auth/device" in " ".join(result.output.split())

    # A saved key for a DIFFERENT cloud is never sent anywhere else.
    FakeDeviceClient.instances.clear()
    (home / "cloud.json").write_text(json.dumps(
        {"url": "https://other.example", "org_id": "org_9", "api_key": "epik_other"}
    ))
    result = CliRunner().invoke(app, ["login"])
    assert result.exit_code == 0, result.output
    start = [c for i in FakeDeviceClient.instances for c in i.calls if c["url"].endswith("/auth/device/start")]
    assert "replaces_key" not in start[0]["json"]


def _login_with_whoami(home, monkeypatch, whoami: dict):
    """Run `epi cloud login` against a server whose whoami returns ``whoami``."""
    import time
    import webbrowser

    import httpx

    class WithPlan(FakeDeviceClient):
        def get(self, url, **kwargs):
            if url.endswith("/whoami"):
                self.calls.append({"method": "GET", "url": url})

                class W:
                    status_code = 200
                    headers: dict[str, str] = {}

                    def json(self):
                        return whoami

                return W()
            resp = super().get(url, **kwargs)
            inner = resp.json

            def json_with_customer():
                body = inner()
                if body.get("status") == "authorized":
                    body["customer_label"] = "Acme Bank"
                return body

            resp.json = json_with_customer
            return resp

    monkeypatch.setattr(httpx, "Client", WithPlan)
    monkeypatch.setattr(webbrowser, "open", lambda url: True)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    result = CliRunner().invoke(app, ["login"])
    assert result.exit_code == 0, result.output
    return " ".join(result.output.split())


def test_login_on_free_does_not_promise_witnessing(home, monkeypatch):
    out = _login_with_whoami(home, monkeypatch, {"org_name": "Acme AI", "plan": "free", "hosted_witness": False})
    assert "Recording for Acme Bank" in out
    assert "witnessed automatically" not in out
    assert "This workspace is on Free" in out
    assert "comes with the paid plans" in " ".join(out.split())


def test_login_on_paid_plan_says_runs_are_witnessed(home, monkeypatch):
    out = _login_with_whoami(home, monkeypatch, {"org_name": "Acme AI", "plan": "startup", "hosted_witness": True})
    assert "Recording for Acme Bank — new runs are witnessed automatically" in out
    assert "on Free" not in out


def test_login_against_older_server_promises_nothing_about_witnessing(home, monkeypatch):
    out = _login_with_whoami(home, monkeypatch, {"org_name": "Acme AI"})
    assert "Recording for Acme Bank — no secrets to copy." in out
    assert "witnessed automatically" not in out
    assert "on Free" not in out
