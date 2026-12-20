from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..skills import Stage
    from ..workspace import RunWorkspace


class AgentHooks:
    """Override ``after_stage`` to add code that runs when a stage is approved."""

    def after_stage(self, stage: "Stage", output: str, ws: "RunWorkspace") -> None:
        return None
