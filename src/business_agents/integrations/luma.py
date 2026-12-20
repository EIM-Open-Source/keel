"""Luma (lu.ma) event publisher — STARTER STUB.

Luma offers an API for creating events (it requires a Luma plan with API access and an API
key). The exact endpoint, auth header and field names must be taken from Luma's current API
documentation before this is used; they are intentionally not hard-coded here.

To finish this integration:
  1. Read Luma's API docs and fill in ``CREATE_EVENT_URL`` and ``_headers``.
  2. Adjust ``to_luma_payload`` to the documented field names.
  3. Set LUMA_API_KEY in your environment (never commit it).
The same pattern works for any other event platform: write a class with ``publish(listing)``.
"""

from __future__ import annotations

import os

CREATE_EVENT_URL: str | None = None  # TODO: from Luma's API docs


def to_luma_payload(listing: dict) -> dict:
    """Map our platform-neutral listing (see skills/event-agent/stages/04-listing.md) to Luma fields.

    Field names on the right are placeholders until checked against Luma's docs.
    """
    location = listing.get("location") or {}
    return {
        "name": listing["name"],
        "description_md": listing.get("description_markdown", ""),
        "start_at": listing.get("start_at"),
        "end_at": listing.get("end_at"),
        "timezone": listing.get("timezone"),
        "meeting_url": location.get("meeting_url"),
        "geo_address": location.get("address"),
        "max_capacity": listing.get("capacity"),
        "require_rsvp_approval": listing.get("require_approval", False),
    }


class LumaPublisher:
    name = "luma"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.environ.get("LUMA_API_KEY")

    def publish(self, listing: dict) -> dict:
        if not listing.get("start_at") or not listing.get("end_at"):
            raise ValueError("Event dates are not confirmed yet (start_at/end_at are null). Confirm them first.")
        if CREATE_EVENT_URL is None or not self.api_key:
            raise NotImplementedError(
                "Luma publishing is a stub: set CREATE_EVENT_URL from Luma's API docs and LUMA_API_KEY. "
                "Use `--platform dry-run` to preview the payload."
            )
        raise NotImplementedError("Implement the HTTP call per Luma's API docs (see module docstring).")
