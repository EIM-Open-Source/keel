"""End to end over stdio, exactly as Claude Desktop talks to the server."""

import json
import sys

import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from conftest import REPO, SKILLS


def test_mcp_server_over_stdio(tmp_path):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "keel.mcp_server"],
        env={
            "KEEL_DATABASE_URL": f"sqlite:///{tmp_path / 'mcp.db'}",
            "KEEL_SKILLS_DIR": str(SKILLS),
            "KEEL_CONTEXT_DIR": str(tmp_path),
            "KEEL_LOGS_DIR": str(tmp_path / "logs"),
        },
        cwd=str(tmp_path),  # Claude Desktop starts servers from an unrelated folder
    )

    async def scenario():
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            assert {"list_agents", "start_run", "save_stage_output", "approve_stage", "get_run"} <= tools
            prompts = {p.name for p in (await session.list_prompts()).prompts}
            assert {"blog-agent", "event-agent", "business-orchestrator", "set-up-business-profile"} <= prompts
            got = await session.get_prompt("set-up-business-profile", {"website": "https://example.com"})
            text = got.messages[0].content.text
            assert "https://example.com" in text and "save_business_profile" in text

            result = await session.call_tool("start_run", {"agent": "blog-agent", "title": "T", "brief": "B"})
            assert not result.is_error
            started = json.loads(result.content[0].text)
            assert started["next_stage"]["stage"] == "clarity"

            result = await session.call_tool("save_stage_output", {"run_id": started["run_id"], "stage": "clarity", "content": "# C"})
            assert not result.is_error
            result = await session.call_tool("approve_stage", {"run_id": started["run_id"], "stage": "clarity"})
            assert json.loads(result.content[0].text)["next_stage"]["stage"] == "outline"

            bad = await session.call_tool("start_run", {"agent": "nope", "title": "T", "brief": "B"})
            assert bad.is_error and "Unknown agent" in bad.content[0].text

    anyio.run(scenario)


def test_orchestrator_guide_explains_profile_interview():
    from keel.config import Settings
    from keel.service import AgentService

    guide = AgentService(Settings()).orchestrator_instructions()
    assert "Filling in the business profile" in guide
    assert "save_business_profile" in guide and "Never invent" in guide
