"""Contract tests for composable dashboard API route modules."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alice_cli.web_server import app
from alice_cli.web_routes import RouteDeps, safe_call

EXPECTED_OPS_ROUTES = {
    ("GET", "/api/curator"),
    ("PUT", "/api/curator/paused"),
    ("POST", "/api/curator/run"),
    ("GET", "/api/learning/graph"),
    ("GET", "/api/learning/node"),
    ("DELETE", "/api/learning/node"),
    ("PUT", "/api/learning/node"),
    ("POST", "/api/ops/prompt-size"),
    ("POST", "/api/ops/dump"),
    ("POST", "/api/ops/config-migrate"),
    ("POST", "/api/ops/debug-share"),
}


def test_extracted_ops_routes_registered():
    registered = {
        (method, route.path)
        for route in app.routes
        if hasattr(route, "methods") and hasattr(route, "path")
        for method in (route.methods or [])
    }
    assert EXPECTED_OPS_ROUTES.issubset(registered)


def test_route_modules_do_not_import_god_file():
    import ast

    root = Path(__file__).resolve().parents[2] / "alice_cli" / "web_routes"
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.module != "alice_cli.web_server", path
            elif isinstance(node, ast.Import):
                assert all(a.name != "alice_cli.web_server" for a in node.names), path


def test_safe_call_returns_default_on_failure():
    class Mod:
        @staticmethod
        def ok():
            return 42

        @staticmethod
        def bad():
            raise RuntimeError("boom")

    assert safe_call(Mod, "ok", 0) == 42
    assert safe_call(Mod, "bad", 0) == 0
    assert safe_call(Mod, "missing", "fallback") == "fallback"


def test_domain_routers_exist_and_context_is_scoped():
    from alice_cli.web_routes import ServerContext

    root = Path(__file__).resolve().parents[2] / "alice_cli" / "web_routes"
    for domain in ("sessions", "skills", "mcp", "cron", "profiles", "pty", "admin", "ops", "models"):
        assert (root / f"{domain}.py").is_file(), domain
    ctx = ServerContext("alice_cli.web_server", ("_log",))
    assert ctx._log is not None
    with pytest.raises(AttributeError):
        _ = ctx._nonexistent_helper


def test_ops_pydantic_models_are_module_level():
    """Local models break FastAPI's annotation resolution (422 / ignored body)."""
    import ast

    from alice_cli.web_routes import ops

    tree = ast.parse(Path(ops.__file__).read_text(encoding="utf-8"))
    top_level = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
    nested = {
        n.name
        for fn in tree.body if isinstance(fn, ast.FunctionDef)
        for n in ast.walk(fn) if isinstance(n, ast.ClassDef)
    }
    assert not nested
    assert {"CuratorPause", "LearningNodeRef", "LearningNodeEdit", "DebugShareRequest"} <= top_level


def test_ops_route_invokes_injected_deps(tmp_path, monkeypatch):
    from alice_cli.web_server import _SESSION_HEADER_NAME, _SESSION_TOKEN

    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    # /api/curator is read-only and uses deps.safe_call via the injected RouteDeps.
    client = TestClient(app, raise_server_exceptions=False)
    client.headers[_SESSION_HEADER_NAME] = _SESSION_TOKEN
    resp = client.get("/api/curator")
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), dict)
