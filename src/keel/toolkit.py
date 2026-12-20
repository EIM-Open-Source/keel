"""Helpers for writing a Keel tool in Python.

    from keel.toolkit import run, fail

    def main(query: str, limit: int = 10):
        if not query.strip():
            fail("query is empty")
        return {"results": [...]}

    run(main)

``run`` reads the inputs (JSON on stdin), calls your function with them as keyword arguments and
prints the result as JSON. ``fail`` stops with a message the AI and the owner will see.
``settings()`` gives you Keel's settings (database, folders) so a tool can read runs and memory.
"""

from __future__ import annotations

import json
import sys
from typing import Callable, NoReturn


class ToolFailure(Exception):
    pass


def fail(message: str) -> NoReturn:
    raise ToolFailure(message)


def inputs() -> dict:
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    data = json.loads(raw) if raw.strip() else {}
    if not isinstance(data, dict):
        fail("inputs must be a JSON object")
    return data


def settings():
    from .config import Settings

    return Settings()


def run(fn: Callable[..., object]) -> None:
    try:
        result = fn(**inputs())
    except ToolFailure as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except TypeError as exc:  # wrong inputs for the function
        print(f"bad inputs: {exc}", file=sys.stderr)
        sys.exit(1)
    sys.stdout.write(json.dumps(result, ensure_ascii=False, default=str))
    sys.stdout.flush()
