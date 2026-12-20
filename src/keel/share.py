"""`keel share`: put this computer's Keel on the internet as a remote connector.

Runs the MCP server with OAuth (oauth.py) on 127.0.0.1 and a tunnel that gives it an HTTPS
address, so Claude's custom connectors, ChatGPT, the Claude mobile app and always-on assistants
can reach it. Nothing is reachable without the owner approving each app.

Tunnels:
* tailscale  — Tailscale Funnel: a stable https://<machine>.<tailnet>.ts.net address. Needs Tailscale
               installed, signed in, and Funnel allowed for the machine.
* cloudflare — a Cloudflare quick tunnel (cloudflared): no account needed, but the address changes
               every time, so the connector has to be added again after a restart. Good for trying it.
* --url      — your own tunnel or proxy (named Cloudflare tunnel, ngrok domain, Caddy...) that
               forwards HTTPS to 127.0.0.1:<port>.

Spec: docs/remote-connector.md.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from . import paths

CLOUDFLARE_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


class ShareError(Exception):
    pass


def pick_tunnel(requested: str) -> str:
    if requested != "auto":
        return requested
    if shutil.which("tailscale"):
        return "tailscale"
    if shutil.which("cloudflared"):
        return "cloudflare"
    raise ShareError(
        "No tunnel program found. Install one of these, then run `keel share` again:\n"
        "  Tailscale (stable address): https://tailscale.com/download, then allow Funnel for this machine\n"
        "  cloudflared (quick try, address changes each time): https://developers.cloudflare.com/cloudflare-one/"
        "connections/connect-networks/downloads/\n"
        "Or run your own tunnel to 127.0.0.1:<port> and pass its address with --url.")


def tailscale_url(status_json: str) -> str:
    """https://<machine>.<tailnet>.ts.net from `tailscale status --json`."""
    try:
        name = (json.loads(status_json).get("Self") or {}).get("DNSName", "").rstrip(".")
    except ValueError:
        name = ""
    if not name:
        raise ShareError("Tailscale is not signed in on this computer (`tailscale up`).")
    return f"https://{name}"


def start_tunnel(kind: str, port: int, timeout: float = 45) -> tuple[str, subprocess.Popen]:
    target = f"http://127.0.0.1:{port}"
    if kind == "tailscale":
        status = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=20)
        url = tailscale_url(status.stdout)
        proc = subprocess.Popen(["tailscale", "funnel", str(port)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(2)
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise ShareError(f"Tailscale Funnel did not start:\n{out.strip()}\n"
                             "Funnel must be allowed for this machine in the Tailscale admin console.")
        return url, proc
    if kind == "cloudflare":
        proc = subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--url", target],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        found: list[str] = []

        def read():
            for line in proc.stdout:  # type: ignore[union-attr]
                m = CLOUDFLARE_URL_RE.search(line)
                if m and not found:
                    found.append(m.group(0))

        threading.Thread(target=read, daemon=True).start()
        deadline = time.time() + timeout
        while not found and time.time() < deadline and proc.poll() is None:
            time.sleep(0.2)
        if not found:
            proc.terminate()
            raise ShareError("cloudflared did not report a tunnel address. Check your internet connection and try again.")
        return found[0], proc
    raise ShareError(f"Unknown tunnel {kind!r}: use tailscale, cloudflare, or --url.")


def write_share_file(url: str, tunnel: str) -> None:
    f = paths.share_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"url": url, "tunnel": tunnel, "pid": os.getpid(), "started_at": int(time.time())}),
                 encoding="utf-8")


def remove_share_file() -> None:
    try:
        info = json.loads(paths.share_file().read_text(encoding="utf-8"))
        if info.get("pid") == os.getpid():
            paths.share_file().unlink()
    except (OSError, ValueError):
        pass


def watch_requests(settings, interactive: bool, stop: threading.Event) -> None:
    """Print each new sign-in request; in a terminal, ask the owner to approve it right here."""
    from . import oauth

    seen: set[str] = set()
    while not stop.is_set():
        try:
            for req in oauth.pending(settings):
                if req["id"] in seen:
                    continue
                seen.add(req["id"])
                print(f"\n🔑 {req['client']} wants to connect (code {req['code']}, returns to {req['redirect_host']}).",
                      flush=True)
                if interactive:
                    answer = input("   Approve if the code matches the sign-in page. Approve? [y/N] ").strip().lower()
                    try:
                        oauth.decide(settings, req["id"], answer in ("y", "yes"), caller="cli")
                        print("   ✅ Approved." if answer in ("y", "yes") else "   Denied.", flush=True)
                    except ValueError as exc:
                        print(f"   {exc}", flush=True)
                else:
                    print(f"   Approve it in the dashboard (Connect) or run: keel connector approve {req['code']}", flush=True)
        except Exception:
            pass
        stop.wait(2)


def share(settings, tunnel: str = "auto", port: int = 8766, url: str = "") -> int:
    from .mcp_server import run_http

    proc = None
    try:
        if url:
            kind = "own"
            if not url.startswith("https://"):
                raise ShareError("--url must be an https:// address that forwards to 127.0.0.1:%d" % port)
        else:
            kind = pick_tunnel(tunnel)
            print(f"Starting the {kind} tunnel…", flush=True)
            url, proc = start_tunnel(kind, port)
    except ShareError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    url = url.rstrip("/")
    write_share_file(url, kind)
    settings.log.info("mcp", "share_started", f"Remote connector on at {url}", data={"url": url, "tunnel": kind})
    print(f"""
✅ Keel is reachable as a remote connector:

   {url}/mcp

Add that URL as a custom connector (Claude: Settings → Connectors → Add custom connector; ChatGPT or
another assistant: its connector or app settings). The app opens a sign-in page with a code; approve
it here, in the dashboard (Connect), or with `keel connector approve CODE`.
{"Note: this quick-tunnel address changes every time; re-add the connector after a restart." if kind == "cloudflare" else ""}
Press Ctrl-C to stop sharing.
""", flush=True)
    stop = threading.Event()
    threading.Thread(target=watch_requests, args=(settings, sys.stdin.isatty(), stop), daemon=True).start()
    try:
        run_http(settings, port, url)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        remove_share_file()
        if proc is not None:
            proc.terminate()
        settings.log.info("mcp", "share_stopped", "Remote connector off", data={"url": url})
        print("\nStopped sharing.", flush=True)
    return 0
