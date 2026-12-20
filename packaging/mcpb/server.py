"""Entry point of the Business Agents Claude Desktop extension (.mcpb).

Claude Desktop runs this with uv, which installs the dependencies from pyproject.toml.
The bundled default skills ship next to this file's folder; the user's own copy lives in
their Business Agents folder (shared with the Mac app). Never print to stdout here.
"""

import os
import sys
from pathlib import Path

BUNDLE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("BUSINESS_AGENTS_APP_MODE", "1")
os.environ.setdefault("BUSINESS_AGENTS_RESOURCES", str(BUNDLE / "resources"))

from business_agents.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    main()
