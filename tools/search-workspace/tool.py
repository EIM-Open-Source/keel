"""Search run documents, agent memory and the business profile."""

import re

from keel.toolkit import fail, run, settings


def snippet(text: str, words: list[str], width: int = 220) -> str:
    lower = text.lower()
    pos = min((lower.find(w) for w in words if lower.find(w) >= 0), default=0)
    start = max(0, pos - width // 3)
    piece = re.sub(r"\s+", " ", text[start:start + width]).strip()
    return ("…" if start else "") + piece + ("…" if start + width < len(text) else "")


def main(query: str, where: list | None = None, limit: int = 10):
    words = [w.lower() for w in query.split()]
    if not words:
        fail("query is empty")
    where = where or ["documents", "memory", "profile"]
    unknown = set(where) - {"documents", "memory", "profile"}
    if unknown:
        fail(f"where can only contain documents, memory, profile (not {', '.join(sorted(unknown))})")
    s = settings()
    store = s.store()
    results = []
    if "documents" in where:
        for d in store.search_documents(query, limit):
            results.append({"place": "documents", "run_id": d["run_id"], "agent": d["agent"], "run_title": d["title"],
                            "document": d["name"], "snippet": snippet(d["content"], words)})
    if "memory" in where:
        for m in store.recall(query=query, limit=limit):
            results.append({"place": "memory", "memory_id": m["id"], "scope": m["scope"], "collection": m["collection"],
                            "snippet": snippet(m["content"], words)})
    if "profile" in where:
        profile = s.business_profile()
        if profile and all(w in profile.lower() for w in words):
            results.append({"place": "profile", "snippet": snippet(profile, words)})
    return {"query": query, "count": len(results), "results": results}


run(main)
