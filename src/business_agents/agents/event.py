from __future__ import annotations

import json

from ..integrations.base import extract_json_block
from .base import AgentHooks

LISTING_KEYS = {"name", "summary", "description_markdown", "format", "start_at", "end_at", "timezone", "location"}


class EventHooks(AgentHooks):
    def after_stage(self, stage, output, ws) -> list[str]:
        if stage.name not in ("listing", "publish"):
            return []
        listing = extract_json_block(output)
        if listing is None:
            return [f"⚠️ The {stage.name} stage had no ```json listing."]
        notes = []
        missing = LISTING_KEYS - listing.keys()
        if missing:
            notes.append(f"⚠️ Event listing is missing keys: {sorted(missing)}")
        ws.save("event-listing.json", json.dumps(listing, indent=2, ensure_ascii=False))
        notes.append(f"✅ Event listing saved to {ws.ref} as event-listing.json")
        if stage.name == "publish":
            notes.append(f"Push it to your event platform with: business-agents publish-event {ws.run_id}")
            if listing.get("name"):
                when = str(listing.get("start_at") or "")[:10]
                fmt = listing.get("format") or ""
                ws.store.remember("event-agent", "past-events", f"{when} {listing['name']} ({fmt}) — {listing.get('summary', '')}".strip(),
                                  key=f"{when} {listing['name']}".strip(), source_run_id=ws.run_id,
                                  data=json.dumps({k: listing.get(k) for k in ("name", "start_at", "format", "capacity", "tags")}))
                notes.append("🧠 Remembered in past-events")
        return notes
