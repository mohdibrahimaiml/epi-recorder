"""The MCP registry entry must point at a package that can actually start.

Publishing to the Official MCP Registry works only if, at the moment of
``mcp-publisher publish``:

  - the server name is reverse-DNS under the GitHub account, and the same
    string appears as an ``mcp-name:`` marker in the README of the PyPI
    package named in ``packages[].identifier`` (that marker is how the
    registry proves the publisher owns the package),
  - every registry field obeys the official schema (100-character description,
    a concrete version, no ranges),
  - ``uvx <identifier>`` starts the server. The registry installs the package
    and runs an executable named after it, so the identifier must be a console
    script. ``epi-recorder`` ships ``epi``, ``epi-register``, ``epi-mcp`` and
    ``epi-mcp-http`` and no ``epi-recorder`` executable, which is exactly why
    the thin ``epi-recorder-mcp`` distribution exists,
  - the three version numbers (root project, sibling distribution, registry
    manifest) agree, or the registry advertises a release nobody can install.

Deliberately stdlib-only (tomllib + json), like tests/test_publish_workflow.py,
so it also runs in the Windows-installer release gate.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANIFEST = REPO / "server.json"
SIBLING = REPO / "mcp_package"
SIBLING_PYPROJECT = SIBLING / "pyproject.toml"
SIBLING_README = SIBLING / "README.md"

NAME = "io.github.mohdibrahimaiml/epi-recorder-mcp"
IDENTIFIER = "epi-recorder-mcp"


def _root_version() -> str:
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    return data["project"]["version"]


def _sibling() -> dict:
    assert SIBLING_PYPROJECT.is_file(), "mcp_package/pyproject.toml missing"
    return tomllib.loads(SIBLING_PYPROJECT.read_text(encoding="utf-8"))


def _manifest() -> dict:
    assert MANIFEST.is_file(), "server.json missing: the registry entry cannot be published"
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_manifest_name_is_reverse_dns_and_owned():
    name = _manifest()["name"]
    assert re.fullmatch(r"io\.github\.[a-z0-9-]+/[a-z0-9._-]+", name), name
    assert name == NAME


def test_readme_carries_the_ownership_marker():
    """mcp-publisher refuses to publish without this exact marker on PyPI."""
    marker = re.search(r"mcp-name:\s*(\S+)\s*-->", SIBLING_README.read_text(encoding="utf-8"))
    assert marker, "mcp_package/README.md has no <!-- mcp-name: ... --> marker"
    assert marker.group(1) == _manifest()["name"], (
        "the mcp-name marker must equal server.json name, or the registry "
        "cannot prove ownership of the package"
    )


def test_manifest_description_fits_the_schema():
    description = _manifest()["description"]
    assert isinstance(description, str) and 1 <= len(description) <= 100, len(description)


def test_package_identifier_is_a_console_script():
    """`uvx <identifier>` only works if the package provides that executable."""
    scripts = set(_sibling().get("project", {}).get("scripts", {}))
    package = _manifest()["packages"][0]
    assert package["registryType"] == "pypi"
    assert package["runtimeHint"] == "uvx"
    assert package["transport"]["type"] == "stdio"
    assert package["identifier"] == IDENTIFIER
    assert package["identifier"] in scripts, (
        f"{package['identifier']!r} is not a console script of "
        f"{SIBLING.name}: uvx would fail with "
        f"'An executable named ... is not provided by package'"
    )


def test_versions_agree_everywhere():
    root = _root_version()
    sibling = _sibling()["project"]["version"]
    manifest = _manifest()
    assert sibling == root, f"mcp_package is {sibling}, epi-recorder is {root}"
    assert manifest["version"] == root, f"server.json is {manifest['version']}, epi-recorder is {root}"
    assert manifest["packages"][0]["version"] == root


def test_sibling_depends_on_the_matching_recorder_with_the_mcp_extra():
    deps = _sibling()["project"]["dependencies"]
    dep = next(d for d in deps if d.startswith("epi-recorder"))
    assert "[mcp]" in dep, "without the extra the server exits: 'needs the mcp package'"
    assert f">={_root_version()}" in dep, "the floor must match the released recorder"


def test_registry_links_land_on_the_mcp_setup_page():
    """Download sites copy the registry entry and send "Download" clicks to it.

    The links must land on a page whose first lines say how to install: the
    Claude Desktop bundle and the one-line config for every other client.
    """
    manifest = _manifest()
    subfolder = manifest["repository"].get("subfolder")
    assert subfolder == "mcp_package" and (REPO / subfolder / "README.md").is_file()
    assert manifest.get("websiteUrl", "").endswith("/tree/main/mcp_package")
    head = "\n".join(SIBLING_README.read_text(encoding="utf-8").splitlines()[:30])
    assert '"args":["epi-recorder-mcp"]' in head and ".mcpb" in head


def test_main_readme_shows_mcp_setup_near_the_top():
    """A visitor sent to the repository from a download page must not scroll for it."""
    head = "\n".join((REPO / "README.md").read_text(encoding="utf-8").splitlines()[:40])
    assert '"args":["epi-recorder-mcp"]' in head


def test_release_notes_say_which_file_is_the_mcp_server():
    """The Release page is where people look for "the download"; the .exe there
    is the CLI. Every release cut by the workflow must say so up front."""
    header = (REPO / ".github" / "release-notes-header.md").read_text(encoding="utf-8")
    assert '"args":["epi-recorder-mcp"]' in header
    assert "epi-setup-*.exe" in header and "epi-recorder-mcp-*.mcpb" in header
    workflow = (REPO / ".github" / "workflows" / "cut-release.yml").read_text(encoding="utf-8")
    assert "cat .github/release-notes-header.md changelog-section.md > release-notes.md" in workflow


# The Claude Desktop bundle (mcp_package/bundle) is a second way to install the
# same server. It pins the recorder exactly: a bundle is a file people keep, and
# it must start the release it was attached to, not whatever is newest.
BUNDLE = SIBLING / "bundle"


def _bundle_manifest() -> dict:
    return json.loads((BUNDLE / "manifest.json").read_text(encoding="utf-8"))


def _bundle_project() -> dict:
    return tomllib.loads((BUNDLE / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def test_bundle_versions_agree_and_pin_the_recorder_exactly():
    root = _root_version()
    assert _bundle_manifest()["version"] == root, "mcp_package/bundle/manifest.json version"
    project = _bundle_project()
    assert project["version"] == root, "mcp_package/bundle/pyproject.toml version"
    assert project["dependencies"] == [f"epi-recorder[mcp]=={root}"]


def test_bundle_manifest_is_a_uv_bundle_that_runs_the_packaged_server():
    manifest = _bundle_manifest()
    assert manifest["manifest_version"] == "0.4"  # the uv server type needs 0.4
    assert manifest["name"] == IDENTIFIER
    assert manifest["description"] == _manifest()["description"]
    assert manifest["license"] == "Apache-2.0"
    server = manifest["server"]
    assert server["type"] == "uv"
    entry = server["entry_point"]
    assert (BUNDLE / entry).is_file()
    assert server["mcp_config"] == {
        "command": "uv",
        "args": ["run", "--directory", "${__dirname}", entry],
        "env": {"EPI_MCP_OUTPUT_DIR": "${user_config.output_dir}"},
    }
    # The install-time folder choice the env mapping consumes.
    output_dir = manifest["user_config"]["output_dir"]
    assert output_dir["type"] == "directory"
    assert output_dir["required"] is False
    # The same function the PyPI console script runs.
    assert _sibling()["project"]["scripts"][IDENTIFIER] == "epi_mcp.server:main"
    assert "from epi_mcp.server import main" in (BUNDLE / entry).read_text(encoding="utf-8")
    # uv bundles must not ship dependencies; the host installs them.
    assert not (BUNDLE / "server" / "lib").exists() and not (BUNDLE / "server" / "venv").exists()
    ignored = (BUNDLE / ".mcpbignore").read_text(encoding="utf-8").split()
    assert ".venv/" in ignored and "uv.lock" in ignored
    assert _bundle_project()["requires-python"] == manifest["compatibility"]["runtimes"]["python"]


def test_bundle_icon_is_a_512px_png():
    data = (BUNDLE / _bundle_manifest()["icon"]).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    assert (width, height) == (512, 512)


def test_publish_workflow_attaches_the_bundle_and_lists_it_in_the_registry():
    workflow = (REPO / ".github" / "workflows" / "publish-mcp-pypi.yml").read_text(encoding="utf-8")
    assert "\n  bundle:\n" in workflow
    assert "@anthropic-ai/mcpb@2.1.2 pack tagged/mcp_package/bundle" in workflow
    assert "ref: refs/tags/${{ steps.version.outputs.tag }}" in workflow
    assert "python tagged/scripts/smoke_mcpb.py" in workflow and "--seal" in workflow
    assert "needs: [publish-mcp, bundle]" in workflow
    assert "needs.bundle.result == 'success'" in workflow
    assert 'registryType: "mcpb"' in workflow and "fileSha256: $sha" in workflow
    assert (REPO / "scripts" / "smoke_mcpb.py").is_file()
