"""Human-in-the-loop checkpoints between stages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .skills import Stage


@dataclass
class Decision:
    action: str  # "approve" | "revise" | "stop"
    feedback: str = ""


class Reviewer(Protocol):
    def review(self, stage: Stage, output: str, path: str) -> Decision: ...


class AutoApprove:
    """Approve every stage without asking (useful for batch runs and demos)."""

    def review(self, stage: Stage, output: str, path: str) -> Decision:
        return Decision("approve")


class ConsoleReviewer:
    """Ask the person at the terminal to approve, revise, or stop after each stage."""

    def __init__(self, show_output: bool = True):
        self.show_output = show_output

    def review(self, stage: Stage, output: str, path: str) -> Decision:
        if self.show_output:
            print("\n" + "=" * 80 + f"\n{stage.title}\n" + "=" * 80 + f"\n{output}\n")
        print(f"Saved to {path}  (you can also edit that file directly before approving)")
        while True:
            choice = input("[a]pprove, [r]evise with feedback, [s]top here? ").strip().lower()
            if choice in ("a", "approve", ""):
                return Decision("approve")
            if choice in ("s", "stop"):
                return Decision("stop")
            if choice in ("r", "revise"):
                print("Feedback / answers to open questions (finish with an empty line):")
                lines = []
                while (line := input()) != "":
                    lines.append(line)
                return Decision("revise", "\n".join(lines))
