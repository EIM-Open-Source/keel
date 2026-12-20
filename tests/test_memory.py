"""Agent memory: one table for every agent, collections declared in SKILL.md."""

import json

import pytest

from business_agents.service import AgentService, ServiceError
from business_agents.skills import load_skill

from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def test_collections_come_from_skill_md():
    blog = load_skill(SKILLS / "blog-agent")
    assert [m.collection for m in blog.memory][:2] == ["lessons", "published-posts"]
    assert blog.memory_collection("published-posts").key == "slug"
    clarity = load_skill(SKILLS / "clarity-agent")
    assert clarity.memory_collection("customer-voice").scope("clarity-agent") == "business"


def test_remember_recall_replace_and_forget(store_settings):
    svc = AgentService(store_settings)
    svc.remember("blog-agent", "lessons", "Owner hates the word 'leverage'.")
    first = svc.remember("event-agent", "speakers", "Sam Lee — tax talk — unconfirmed", key="Sam Lee")
    again = svc.remember("event-agent", "speakers", "Sam Lee — tax talk — confirmed for May", key="Sam Lee")
    assert again["id"] == first["id"] and "confirmed for May" in again["content"]

    # Shared collections are stored business-wide, whichever agent saves them.
    q = svc.remember("blog-agent", "customer-voice", '"I dread opening my books in January"')
    assert q["scope"] == "business"

    blog = svc.recall("blog-agent")
    assert {m["collection"] for m in blog} == {"lessons", "customer-voice"}  # not event-agent's speakers
    assert [m["content"] for m in svc.recall(query="LEVERAGE")] == ["Owner hates the word 'leverage'."]

    svc.forget(first["id"])
    assert svc.recall("event-agent", "speakers") == []
    with pytest.raises(ServiceError):
        svc.forget(first["id"])


def test_remember_validates(settings):
    svc = AgentService(settings)
    with pytest.raises(ServiceError, match="no memory collection"):
        svc.remember("blog-agent", "speakers", "x")
    with pytest.raises(ServiceError, match="key"):
        svc.remember("blog-agent", "published-posts", "A post")
    with pytest.raises(ServiceError):
        svc.remember("nope", "lessons", "x")


def test_start_run_includes_memory(settings):
    svc = AgentService(settings)
    svc.remember("blog-agent", "lessons", "Keep posts under 1200 words.")
    svc.remember("clarity-agent", "insights", "Best clients come from referrals.")
    svc.remember("event-agent", "lessons", "Not for the blog agent.")
    memory = svc.start_run("blog-agent", "Post", "brief")["memory"]
    names = {c["collection"] for c in memory["collections"]}
    assert {"lessons", "published-posts", "topic-ideas", "customer-voice", "insights", "offers"} <= names
    assert [i["content"] for i in memory["known"]["lessons"]] == ["Keep posts under 1200 words."]
    assert memory["known"]["insights"][0]["content"].startswith("Best clients")


def test_blog_publish_is_remembered(settings):
    svc = AgentService(settings)
    run_id = svc.start_run("blog-agent", "Post", "brief")["run_id"]
    package = {"title": "VAT deadlines explained", "slug": "vat-deadlines", "seo_title": "t", "meta_description": "When VAT is due.",
               "body_markdown": "# Hi", "cta": "Book a call"}
    for stage in ["clarity", "outline", "draft", "edit", "seo", "media"]:
        svc.save_stage_output(run_id, stage, "ok")
        svc.approve_stage(run_id, stage)
    svc.save_stage_output(run_id, "publish", f"```json\n{json.dumps(package)}\n```")
    notes = svc.approve_stage(run_id, "publish")["notes"]
    assert any("published-posts" in n for n in notes)
    (post,) = svc.recall("blog-agent", "published-posts")
    assert post["key"] == "vat-deadlines" and post["source_run_id"] == run_id
