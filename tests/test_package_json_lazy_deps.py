"""Invariants for what is eager vs lazy in the root ``package.json``.

The root ``package.json`` is installed by ``alice update`` on every user,
including users who never opted into a given browser backend. Anything
listed in ``dependencies`` therefore runs its npm postinstall script for
everyone — including binary-fetching backends, on every update.

The contract:

* ``agent-browser`` IS eager. It is the default Chromium-driving backend
  used whenever the agent makes a browser call without a cloud provider
  configured, so it must already be installed before any session starts.
  Its postinstall is also small.

* ``@askjo/camofox-browser`` is NOT eager. It is an explicit opt-in
  alternative browser backend, selected by the user via
  ``alice native`` → Browser Automation → Camofox, and only used at
  runtime when ``CAMOFOX_URL`` is set. Its postinstall fetches a ~300MB
  Firefox-fork binary, which silently blocked ``alice update`` for
  multi-minute stretches on slow / network-restricted connections
  (notably users in China running through a VPN). The package is
  installed on demand by ``tools_config.py`` ``post_setup_key ==
  "camofox"`` when the user actually selects Camofox.

If a future PR re-adds Camofox (or any other binary-postinstall package)
to root ``dependencies``, this test fails — read the lazy-install
guidance in the ``alice-agent-dev`` skill before changing the
expectations.
"""

from __future__ import annotations

import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


def _root_package_json() -> dict:
    with (REPO_ROOT / "package.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)


def test_camofox_is_not_in_root_dependencies() -> None:
    """Camofox must be opt-in, installed lazily by its post_setup handler."""
    deps = _root_package_json().get("dependencies", {})
    assert "@askjo/camofox-browser" not in deps, (
        "Camofox is a ~300MB binary-postinstall backend that must stay "
        "out of root package.json dependencies. It belongs in the "
        "Camofox post_setup handler in alice_cli/tools_config.py so it "
        "only installs when the user explicitly selects Camofox via "
        "`alice native` → Browser Automation → Camofox."
    )


def test_agent_browser_is_distributed_as_precompiled_binary() -> None:
    """agent-browser 0.45.x is a native Rust CLI, not a root npm dependency.

    It is installed by scripts/install.sh from pinned GitHub release assets
    into $ALICE_HOME/bin, keeping npm out of the Python project root.
    """
    deps = _root_package_json().get("dependencies", {})
    assert "agent-browser" not in deps, (
        "agent-browser must be distributed as a precompiled binary via "
        "scripts/install.sh, not installed through root package.json."
    )
    install_sh = (REPO_ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
    assert 'AGENT_BROWSER_PINNED_VERSION="0.45.1"' in install_sh
    assert "install_agent_browser_binary()" in install_sh
    assert "agent-browser-${_os}-${_arch}" in install_sh

    desktop_pkg = json.loads(
        (REPO_ROOT / "apps" / "desktop" / "package.json").read_text(encoding="utf-8")
    )
    assert desktop_pkg["dependencies"]["@streamdown/math"] == "1.0.2"


def test_root_lockfile_has_no_camofox_entries() -> None:
    """Regenerated lockfiles should not contain Camofox tree entries."""
    lock_path = REPO_ROOT / "package-lock.json"
    if not lock_path.exists():
        # Some CI matrix shards skip lockfile materialization.
        return
    text = lock_path.read_text(encoding="utf-8")
    assert "@askjo/camofox-browser" not in text, (
        "package-lock.json still references @askjo/camofox-browser. "
        "Regenerate the lockfile after removing the dep: "
        "`rm package-lock.json && npm install --package-lock-only "
        "--ignore-scripts --no-fund --no-audit`."
    )
    assert "camoufox-js" not in text, (
        "package-lock.json still references camoufox-js (transitive of "
        "@askjo/camofox-browser). Regenerate the lockfile."
    )
