"""Skip ACP adapter tests when the optional ``acp`` package is absent."""

import pytest

pytest.importorskip("acp")
