"""A2.2: aggregate scoring for the review-prompt eval."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eval_review_prompt.py"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("eval_review_prompt", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_aggregate_counts_every_check(mod):
    results = [
        {"checks": [{"ok": True}, {"ok": False}], "fixture": "a"},
        {"checks": [{"ok": True}], "fixture": "b"},
    ]

    assert mod.aggregate_score(results) == {"passed": 2, "total": 3, "pct": 66.7}


def test_failed_model_call_counts_as_a_failed_check(mod):
    # A broken run must never look like a good score.
    assert mod.aggregate_score([{"error": "boom", "fixture": "a"}]) == {
        "passed": 0,
        "total": 1,
        "pct": 0.0,
    }


def test_empty_results_score_zero(mod):
    assert mod.aggregate_score([]) == {"passed": 0, "total": 0, "pct": 0.0}


def test_min_score_decides_the_exit_code(mod, capsys):
    results = [
        {
            "applied": [],
            "checks": [
                {"check": "first", "detail": "", "ok": True},
                {"check": "second", "detail": "", "ok": False},
            ],
            "fixture": "a",
        }
    ]

    assert mod._print_live(results, min_score=50.0) == 0
    assert mod._print_live(results, min_score=80.0) == 1
    # A run with no checks at all is never a pass.
    assert mod._print_live([], min_score=0.0) == 1
