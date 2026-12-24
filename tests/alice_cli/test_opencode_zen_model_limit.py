"""Regression tests for OpenCode Zen model picker limits."""

import os
from unittest.mock import patch

import alice_cli.providers as providers_mod
from alice_cli.model_switch import list_authenticated_providers


