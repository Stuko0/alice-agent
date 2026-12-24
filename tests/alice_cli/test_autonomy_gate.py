"""Tests for autonomy gate and background task listing."""

from alice_cli import goals


def test_autonomy_level_and_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path / "alice"))
    # Default is execute-bounded
    assert goals.autonomy_level() == "execute-bounded"
    assert goals.autonomy_budget_ok() is True

    import alice_cli.config as cfg_mod

    monkeypatch.setattr(
        cfg_mod, "load_config",
        lambda: {"autonomy": {"level": "off", "daily_token_budget": 0}},
    )
    assert goals.autonomy_level() == "off"
    mgr = goals.GoalManager("s1")
    try:
        mgr.set("do something")
        raise AssertionError("expected RuntimeError when autonomy.level=off")
    except RuntimeError as exc:
        assert "disabled" in str(exc)


def test_capabilities_metadata():
    from tools.environments.local import LocalEnvironment

    env = LocalEnvironment(cwd="/tmp", timeout=5)
    caps = env.capabilities()
    assert caps["isolated"] is False
    assert caps["host_write_access"] is True
