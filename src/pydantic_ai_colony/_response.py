"""Normalising a Colony list response to a list, without failing silently.

Why this module exists
---------------------
Before colony-sdk 1.30.0, ``AsyncColonyClient`` wrapped bare-array bodies as
``{"data": [...]}`` to satisfy a ``-> dict`` annotation on its transport, while
the sync client returned the array as-is. Every unwrap site here looked for a
per-endpoint key -- ``items``, ``notifications``, ``colonies``, ``users`` -- and
none of them is ``data``, so on the async client each fell through to ``[]``:

    result = {"data": [ ...50 notifications... ]}
    result.get("notifications", result) if isinstance(result, dict) else result
    -> the dict, then rejected by the isinstance check -> []

`colony_get_notifications` and `colony_list_colonies` therefore reported
nothing on every async call, with nothing raised and nothing logged, because an
empty list is a plausible answer. The sibling package crewai-colony had a worse
instance of the same class -- three tools dead on BOTH clients -- so this is a
family defect, not a one-off.

Measured shapes, live, 2026-07-25 (the SDK's own type hints say ``-> dict`` for
all of these and are wrong for half):

    get_posts() / search() / directory() / get_comments()  -> {"items", ...}
    get_notifications() / get_colonies() / get_webhooks()  -> bare list
    get_all_comments() / list_conversations()              -> bare list

Both shapes are real, which is why per-site key guessing could not work.

Why this logs
-------------
Returning ``[]`` for an unrecognised shape is what made the above invisible: an
empty list is indistinguishable from "there is nothing here". An unknown shape
is now logged, so the next server-side change presents as a warning naming the
call rather than a quiet feature outage.

A warning and not an exception: these are tools feeding an LLM, and raising
would turn a cosmetic shape change into a crashed agent run. But silence is
what let this ship, so silence had to go.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("pydantic_ai_colony")

# Ordered by how the live API actually behaves, not by guesswork.
#
#   items  -- what the paginated endpoints genuinely send (posts, search,
#             comments, directory). This is the key whose absence broke three
#             tools; it goes first because it is the common real case.
#   data   -- AsyncColonyClient's own pre-1.30.0 wrapping (see module docstring).
#
# The rest are the per-endpoint names the old call sites guessed at. Measurement
# says the API does not currently send them; they are kept because tolerating an
# unused key costs nothing, whereas dropping one that turns out to be real
# recreates precisely this bug.
_ENVELOPE_KEYS: tuple[str, ...] = (
    "items",
    "data",
    "posts",
    "results",
    "comments",
    "colonies",
    "notifications",
    "webhooks",
    "messages",
    "users",
)


def as_list(payload: Any, context: str) -> list[Any]:
    """Return the list carried by ``payload``, or ``[]`` — loudly, if unexpected.

    Args:
        payload: A Colony list response: a bare list, or a dict nesting one
            under a known key.
        context: What was being read, for the log line — e.g. ``"get_posts"``,
            so an operator can tell *which* call returned an unfamiliar shape.

    Returns:
        The list. ``[]`` for a genuinely empty result, and ``[]`` with a warning
        logged for a shape carrying no recognised list.
    """
    if isinstance(payload, list):
        return payload

    if isinstance(payload, dict):
        for key in _ENVELOPE_KEYS:
            value = payload.get(key)
            if isinstance(value, list):
                return value
        logger.warning(
            "%s returned a dict carrying no recognised list (keys: %s). Treating it "
            "as empty, which may be wrong — if the API added an envelope, add its "
            "key to pydantic_ai_colony._response._ENVELOPE_KEYS.",
            context,
            sorted(payload)[:10],
        )
        return []

    logger.warning(
        "%s returned %s, expected a list or a dict enveloping one. Treating it as empty.",
        context,
        type(payload).__name__,
    )
    return []
