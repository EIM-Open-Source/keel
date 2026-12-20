from __future__ import annotations

import json

from ..integrations.base import extract_json_block
from .base import AgentHooks

LISTING_KEYS = {"name", "summary", "description_markdown", "format", "start_at", "end_at", "timezone", "location"}


class EventHooks(AgentHooks):
    def after_stage(self, stage, output, ws) -> None:
        if stage.name not in ("listing", "publish"):
            return
        listing = extract_json_block(output)
        if listing is None:
            print(f"⚠️  {stage.name} stage had no listing JSON.")
            return
        missing = LISTING_KEYS - listing.keys()
        if missing:
            print(f"⚠️  Event listing is missing keys: {sorted(missing)}")
        ws.save("event-listing.json", json.dumps(listing, indent=2, ensure_ascii=False))
        print(f"✅ Event listing saved to {ws.path / 'event-listing.json'}")
        if stage.name == "publish":
            print("   Push it to your event platform with:  business-agents publish-event " + str(ws.path))
