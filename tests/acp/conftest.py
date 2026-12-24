"""Skip the ACP SDK test suite when the optional ``acp`` package is absent."""

import pytest

pytest.importorskip("acp")
