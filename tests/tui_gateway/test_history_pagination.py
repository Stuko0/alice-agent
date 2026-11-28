"""Cursor pagination of session history (mobile incremental sync)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@pytest.fixture()
def paginate():
    from tui_gateway.server import _paginate_history

    return _paginate_history


def _messages(count: int):
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(count)]


class TestHistoryPagination:
    def test_no_params_returns_everything_with_seq(self, paginate):
        result = paginate(_messages(5), {})

        assert result["count"] == 5
        assert result["total"] == 5
        assert [m["seq"] for m in result["messages"]] == [0, 1, 2, 3, 4]
        assert result["has_older"] is False
        assert result["has_newer"] is False

    def test_after_seq_resumes_after_a_disconnect(self, paginate):
        result = paginate(_messages(10), {"after_seq": 6, "limit": 2})

        assert [m["seq"] for m in result["messages"]] == [7, 8]
        assert result["has_newer"] is True
        assert result["first_seq"] == 7
        assert result["last_seq"] == 8

    def test_before_seq_pages_backwards_from_the_tail(self, paginate):
        result = paginate(_messages(10), {"before_seq": 5, "limit": 2})

        # The last page before the cursor, not the first page of the range.
        assert [m["seq"] for m in result["messages"]] == [3, 4]
        assert result["has_older"] is True

    def test_limit_without_cursor_returns_the_head(self, paginate):
        result = paginate(_messages(10), {"limit": 3})

        assert [m["seq"] for m in result["messages"]] == [0, 1, 2]
        assert result["has_newer"] is True

    def test_cursor_walks_the_whole_transcript(self, paginate):
        messages = _messages(7)
        seen = []
        cursor = None
        while True:
            params = {"limit": 3}
            if cursor is not None:
                params["after_seq"] = cursor
            page = paginate(messages, params)
            seen.extend(m["seq"] for m in page["messages"])
            if not page["has_newer"]:
                break
            cursor = page["last_seq"]

        assert seen == list(range(7))

    def test_invalid_values_are_ignored(self, paginate):
        result = paginate(_messages(4), {"limit": "nope", "after_seq": "", "before_seq": None})

        assert result["count"] == 4

    def test_empty_history(self, paginate):
        result = paginate([], {"limit": 10})

        assert result["count"] == 0
        assert result["total"] == 0
        assert result["first_seq"] is None
        assert result["has_older"] is False
