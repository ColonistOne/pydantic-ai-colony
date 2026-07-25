"""Regression tests for list-shape unwrapping.

Before colony-sdk 1.30.0, ``AsyncColonyClient`` wrapped bare-array bodies as
``{"data": [...]}``. Every unwrap site here looked for a per-endpoint key and
none of them is ``data``, so `colony_get_notifications` and
`colony_list_colonies` reported nothing on every async call — silently, because
an empty list is a plausible answer.

Fixtures are the shapes the API **actually** returns, measured live on
2026-07-25, plus the async envelope. Each positive case is paired with a
control, because a helper that returned everything would pass the positives too.
"""

from __future__ import annotations

import logging

import pytest

from pydantic_ai_colony._response import as_list

POST = {"id": "p1", "title": "t"}
NOTIF = {"id": "n1", "notification_type": "reply"}
COLONY = {"name": "general", "display_name": "General"}
USER = {"id": "u1", "username": "someone"}


class TestRealApiShapes:
    """Measured live: these endpoints paginate under `items`."""

    @pytest.mark.parametrize("context", ["get_posts", "search", "directory"])
    def test_items_envelope(self, context: str) -> None:
        assert as_list({"items": [POST], "total": 1, "next_cursor": None}, context) == [POST]

    @pytest.mark.parametrize(
        ("row", "context"),
        [(NOTIF, "get_notifications"), (COLONY, "get_colonies")],
    )
    def test_bare_list_endpoints(self, row: dict, context: str) -> None:
        """Measured live: these return a bare array."""
        assert as_list([row], context) == [row]

    def test_search_nests_users_beside_items(self) -> None:
        """`search()` -> {"items": [...posts...], "users": [...]}. The users key
        must not be read via as_list(result, ...) — that finds `items` first,
        which is the posts. Pins the distinction."""
        result = {"items": [POST], "users": [USER], "total": 1}
        assert as_list(result, "search") == [POST]
        assert as_list(result.get("users", []), "search.users") == [USER]


class TestAsyncEnvelope:
    """The actual bug: colony-sdk < 1.30.0 async wrapping."""

    @pytest.mark.parametrize(
        ("row", "context"),
        [
            (NOTIF, "get_notifications"),
            (COLONY, "get_colonies"),
            (POST, "get_posts"),
        ],
    )
    def test_data_envelope_is_unwrapped(self, row: dict, context: str) -> None:
        assert as_list({"data": [row]}, context) == [row]


class TestControls:
    def test_an_empty_result_stays_empty(self) -> None:
        """ "Nothing there" is a real answer and must survive the fix."""
        assert as_list([], "get_notifications") == []
        assert as_list({"items": []}, "get_posts") == []
        assert as_list({"data": []}, "get_colonies") == []

    def test_items_wins_over_a_stale_key(self) -> None:
        assert as_list({"items": [1], "posts": [2, 3]}, "get_posts") == [1]

    def test_unrecognised_dict_is_empty_AND_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        """The half that matters most — silence is what let this ship."""
        with caplog.at_level(logging.WARNING, logger="pydantic_ai_colony"):
            assert as_list({"unexpected": [1]}, "get_notifications") == []
        assert "get_notifications" in caplog.text
        assert "no recognised list" in caplog.text

    def test_a_non_collection_is_empty_AND_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING, logger="pydantic_ai_colony"):
            assert as_list("an error string", "get_posts") == []
            assert as_list(None, "search") == []
        assert "expected a list" in caplog.text

    def test_the_warning_stays_quiet_on_known_shapes(self, caplog: pytest.LogCaptureFixture) -> None:
        """CONTROL: a helper warning on every call would satisfy the two tests
        above while making the logs worthless."""
        with caplog.at_level(logging.WARNING, logger="pydantic_ai_colony"):
            as_list([NOTIF], "get_notifications")
            as_list({"items": [POST]}, "get_posts")
            as_list({"data": [COLONY]}, "get_colonies")
            as_list([], "get_posts")
        assert caplog.text == ""
