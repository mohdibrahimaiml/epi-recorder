"""A browser test that rendered nothing must not read as a pass.

The viewer workflow sets EPI_REQUIRE_BROWSER=1, and then a missing browser is an error.
Elsewhere it is a skip, so the suite still runs on a machine without one.
"""

from __future__ import annotations

import pytest

from tests.helpers.browser import chromium


@pytest.mark.parametrize(
    ("required", "outcome"),
    [("1", RuntimeError), ("", pytest.skip.Exception)],
    ids=["required", "optional"],
)
def test_missing_browser_is_an_error_only_where_one_is_required(
    monkeypatch, tmp_path, required, outcome
):
    monkeypatch.delenv("EPI_TEST_CHROMIUM", raising=False)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("EPI_REQUIRE_BROWSER", required)
    # Catch the skip as well: let through, it would skip this test and hide the mistake.
    with pytest.raises((RuntimeError, pytest.skip.Exception)) as caught:
        with chromium():
            pass
    assert caught.type is outcome
