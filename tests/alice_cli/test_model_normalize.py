"""Tests for alice_cli.model_normalize — provider-aware model name normalization."""

import pytest

from alice_cli.model_normalize import (
    normalize_model_for_provider,
    _DOT_TO_HYPHEN_PROVIDERS,
    detect_vendor,
)


class TestOpenCodeGoDotPreservation:
    """OpenCode Go model names with dots must pass through unchanged."""

    @pytest.mark.parametrize("model,expected", [
        ("some-model-1.0.3", "some-model-1.0.3"),
        ("gpt-5.4", "gpt-5.4"),
    ])
    def test_dot_preservation(self, model, expected):
        assert normalize_model_for_provider(model, "opencode-go") == expected


class TestDotToHyphenProviders:
    def test_set_is_nonempty(self):
        assert "anthropic" in _DOT_TO_HYPHEN_PROVIDERS


class TestDetectVendor:
    @pytest.mark.parametrize("model,expected", [
        ("gpt-5.4", "openai"),
        ("claude-sonnet-4.6", "anthropic"),
    ])
    def test_detects_known_vendors(self, model, expected):
        assert detect_vendor(model) == expected
