"""Auto-push: `epi cloud login --auto-push` uploads every sealed run.

The push runs after the seal and never breaks it: every failure is one line
on stderr with the command that retries it.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from epi_cli import cloud
from tests.test_cloud_push import SAMPLE, FakeClient, FakeResponse, _client_with

OK_ROUTES = {
    ("POST", "init"): FakeResponse(
        201,
        {
            "id": "art_1",
            "put_url": "/v1/orgs/o1/artifacts/art_1/content",
            "witness_status": "witnessed",
            "signature_check": "valid",
        },
    ),
    ("PUT", "content"): FakeResponse(200, {"stored": True}),
}


@pytest.fixture()
def home(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    for var in ("EPI_CLOUD_URL", "EPI_CLOUD_ORG", "EPI_CLOUD_API_KEY", "EPI_AUTO_PUSH"):
        monkeypatch.delenv(var, raising=False)
    FakeClient.instances.clear()
    return tmp_path


def _login(home: Path, auto_push: bool | None = True) -> None:
    cfg = {"url": "https://cloud.test", "org_id": "o1", "api_key": "epik_x", "customer": "Acme Bank"}
    if auto_push is not None:
        cfg["auto_push"] = auto_push
    (home / "cloud.json").write_text(json.dumps(cfg), encoding="utf-8")


def _sealed(home: Path) -> Path:
    dst = home / "run.epi"
    shutil.copyfile(SAMPLE, dst)
    return dst


def _use(monkeypatch, routes) -> None:
    import httpx

    monkeypatch.setattr(httpx, "Client", _client_with(routes))


def test_pushes_when_auto_push_is_on(home, monkeypatch, capsys):
    _login(home)
    _use(monkeypatch, OK_ROUTES)
    cloud.auto_push_sealed(_sealed(home))
    calls = FakeClient.instances[-1].calls
    init = next(c for c in calls if c["method"] == "POST")
    assert init["url"] == "/v1/orgs/o1/artifacts/init"
    assert init["json"]["agent"] == "Acme Bank"
    assert any(c["method"] == "PUT" for c in calls)
    assert "[EPI] Cloud: pushed run.epi - witness: witnessed" in capsys.readouterr().err


@pytest.mark.parametrize("saved", [False, None])
def test_does_nothing_when_off_or_never_set(home, monkeypatch, capsys, saved):
    _login(home, auto_push=saved)
    _use(monkeypatch, OK_ROUTES)
    cloud.auto_push_sealed(_sealed(home))
    assert FakeClient.instances == []
    assert capsys.readouterr().err == ""


def test_does_nothing_without_a_login(home, monkeypatch, capsys):
    _use(monkeypatch, OK_ROUTES)
    cloud.auto_push_sealed(_sealed(home))
    assert FakeClient.instances == []
    assert capsys.readouterr().err == ""


def test_env_opt_out_wins_over_saved_setting(home, monkeypatch):
    _login(home)
    monkeypatch.setenv("EPI_AUTO_PUSH", "0")
    _use(monkeypatch, OK_ROUTES)
    cloud.auto_push_sealed(_sealed(home))
    assert FakeClient.instances == []


def test_server_error_is_one_line_with_retry(home, monkeypatch, capsys):
    _login(home)
    _use(monkeypatch, {("POST", "init"): FakeResponse(500, {"error": "boom"})})
    cloud.auto_push_sealed(_sealed(home))  # must not raise
    err = capsys.readouterr().err.strip()
    assert err.startswith("[EPI] Cloud: NOT pushed:")
    assert 'retry with: epi cloud push "' in err
    assert len(err.splitlines()) == 1


def test_network_failure_never_raises(home, monkeypatch, capsys):
    _login(home)

    class Down(FakeClient):
        def _call(self, *a, **k):
            raise ConnectionError("unreachable")

    import httpx

    monkeypatch.setattr(httpx, "Client", Down)
    cloud.auto_push_sealed(_sealed(home))
    assert "NOT pushed" in capsys.readouterr().err


def test_changed_file_is_not_pushed(home, monkeypatch, capsys):
    _login(home)
    _use(monkeypatch, OK_ROUTES)
    import zipfile

    src = _sealed(home)
    bad = home / "bad.epi"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(bad, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "steps.jsonl":
                data = data + b"\n"
            zout.writestr(item, data)
    cloud.auto_push_sealed(bad)
    assert FakeClient.instances == []
    assert "changed after it was sealed" in capsys.readouterr().err


def test_record_queues_after_sealing(home, monkeypatch):
    monkeypatch.setenv("EPI_ALLOW_UNSIGNED", "1")
    monkeypatch.setenv("EPI_AUTO_PUSH", "1")
    monkeypatch.setenv("EPI_CLOUD_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("EPI_CLOUD_ORG", "o1")
    monkeypatch.setenv("EPI_CLOUD_API_KEY", "epik_x")
    # Record exit must only stage the outbox entry; delivery is background.
    monkeypatch.setattr(cloud, "deliver_cloud_outbox_in_background", lambda **kwargs: None)
    from epi_recorder import record

    out = home / "rec.epi"
    with record(str(out), goal="auto-push wiring", auto_sign=False):
        pass
    entries = cloud.read_cloud_outbox()
    assert len(entries) == 1
    assert Path(entries[0]["path"]) == out.resolve()
    assert out.is_file()


def test_record_survives_a_push_that_raises(home, monkeypatch):
    def explode(_path, **_kwargs):
        raise RuntimeError("push exploded")

    monkeypatch.setenv("EPI_ALLOW_UNSIGNED", "1")
    monkeypatch.setattr(cloud, "auto_push_sealed", explode)
    from epi_recorder import record

    out = home / "rec.epi"
    with record(str(out), goal="auto-push must not break the seal", auto_sign=False):
        pass
    assert out.is_file()
