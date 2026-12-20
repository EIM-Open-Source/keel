"""The desktop app: one program that is both the dashboard window and the MCP server.

* Double-clicked (no arguments): seed the user's data folder, start the dashboard on
  localhost, and show it in a native window (WKWebView on macOS, via pywebview). If no
  native web view is available, open the dashboard in the default browser instead and keep
  running until Ctrl-C / quit.
* ``<app> mcp``: run the MCP server on stdio. This is what Claude Desktop launches once you
  click "Connect to Claude Desktop" in the app.

PyInstaller builds this into "Business Agents.app" (see packaging/macos/).
"""

from __future__ import annotations

import os
import sys
import time

from . import paths


def _run_mcp() -> None:
    from .mcp_server import main

    main()  # seeds the data folder in app mode


def _run_window(url: str) -> bool:
    """Show the dashboard in a native window. Returns False if no web view is available."""
    try:
        import webview  # pywebview
    except Exception:
        return False
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
    except Exception:
        pass
    webview.create_window("Business Agents", url, width=1280, height=840, min_size=(900, 600))
    try:
        webview.start()
    except Exception:
        return False
    return True


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    # macOS adds -psn_... when launched from Finder on old systems; ignore it.
    argv = [a for a in argv if not a.startswith("-psn_")]
    if argv and argv[0] == "mcp":
        os.environ.setdefault("BUSINESS_AGENTS_APP_MODE", "1")
        return _run_mcp()

    os.environ.setdefault("BUSINESS_AGENTS_APP_MODE", "1")
    paths.seed_home()

    from .config import Settings
    from .web.server import start_server

    settings = Settings()
    settings.store()  # create the database before the first page loads
    port = int(os.environ.get("BUSINESS_AGENTS_PORT", "8765"))
    httpd, url = start_server(settings, port=port)
    start_page = f"{url}/#/welcome"
    window_page = f"{url}/?shell=app#/welcome"  # tells the page it is inside the app window

    if "--browser" in argv or not _run_window(window_page):
        paths.open_url(start_page)
        print(f"Business Agents is running at {url} — press Ctrl-C to quit.", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
    httpd.shutdown()


if __name__ == "__main__":
    main()
