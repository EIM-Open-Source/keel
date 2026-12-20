from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..skills import Stage
    from ..workspace import RunWorkspace


class AgentHooks:
    """Override ``after_stage`` to add code that runs when a stage is approved.

    Return short messages for the person (they are shown in the CLI, UI or Claude). Never
    print: the MCP server talks to Claude Desktop over stdout.
    """

    def after_stage(self, stage: "Stage", output: str, ws: "RunWorkspace") -> list[str]:
        return []
