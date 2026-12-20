"""MCP server: lets Claude Desktop (or Claude Code) run these agents on your computer.

Claude gets tools to list the agents, load each stage's instructions, save what it writes,
record approvals and revisions, and read past runs. Everything is stored in the same
database the local UI shows, so you can watch a run fill in at http://localhost:8765.

Run with ``keel mcp`` (stdio). Claude Desktop starts it for you once it is in
claude_desktop_config.json — see ``keel install-desktop``.

Never print to stdout in this process: stdout carries the MCP protocol.
"""

from __future__ import annotations

import functools
import threading
import time

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, extensions, paths
from .config import Settings
from .service import AgentService, ServiceError

INSTRUCTIONS = """\
Keel: specialist agents (blogging, events, ...) defined as staged workflows.

How to run an agent:
1. If unsure which agent fits, call list_agents (or get_orchestrator_guide for multi-agent goals).
2. Call start_run with the agent, a short title and the owner's brief. It returns the agent's
   instructions, the business profile and the first stage's instructions.
3. For each stage: do exactly what the stage instructions say, show the result to the owner,
   and call save_stage_output with the full deliverable.
4. If the owner approves, call approve_stage: it returns the next stage. If they give feedback,
   call request_revision, rewrite the deliverable, and save it again.
5. Never skip the owner's review, never invent facts, and never publish to an external
   platform unless the owner explicitly approves.
Runs can be resumed later with list_runs and get_run.

Agents work in parallel and report back through the board:
- get_status_board shows what is waiting for the owner, what is in progress, and hand-offs
  (work one agent proposed for another, e.g. clarity-agent -> offer-agent, daily-check-in ->
  blog-agent). Check it at the start of a conversation about the business.
- start_handoff turns a proposed hand-off into a run; dismiss_handoff drops it; hand_off
  proposes new work yourself. Approved stages that contain a ```handoffs block add them
  automatically, and a ```business-profile block updates the business profile.
- New business? Suggest the clarity-agent interview first. Daily: the daily-check-in.
- No business profile yet, or the owner asks for help with it? Interview them and save it
  with save_business_profile: follow "Filling in the business profile" in get_orchestrator_guide.

New agents: the agent-builder agent designs, writes and installs them. Agents can come from
agent packs — separate git repositories (often private, e.g. an agency's own agents) installed
with add_pack; list_packs shows them. Only call sync_pack (commit + push) or new_pack when the
owner clearly asks.

Tools give agents abilities: reading web pages, searching what Keel already knows, querying the
owner's spreadsheets, posting to Slack, and whatever else the owner or their packs add. start_run
and get_agent list the tools an agent uses ("tools", with how to use each); list_keel_tools shows
them all. Call run_tool with the tool's inputs. Tools marked effects "external" send or change
something outside Keel: show the owner exactly what will be sent and pass confirm=true only after
they say yes. If a tool needs a secret (API key), never ask for it in chat: the owner adds it in
the dashboard (Tools page). The tool-builder agent creates new tools with the owner.

Everything Keel does is in its system log. When something fails, or the owner asks what happened
or whether anything is going wrong, call search_logs (filter by level, agent, run_id, tool, time)
or get_log_stats, and explain what you find in plain words. An unexpected error from a Keel
action names its log line ("log #123"): look it up with search_logs before guessing.

Agents have memory that lasts between runs. start_run and get_run include it ("memory": the
collections the agent may save to and the latest entries). Use it, and call remember when
something will help future runs (an owner preference -> lessons; a customer quote ->
customer-voice). recall searches older entries; forget removes one when the owner asks.
If there is no business profile yet, offer to interview the owner and save it with
save_business_profile. open_dashboard opens the local dashboard where they can watch runs and
edit agents.
"""


# Calls that only read: logged at debug level so the log is not flooded by every look-up.
QUIET_TOOLS = {"list_agents", "get_agent", "get_orchestrator_guide", "get_business_profile", "list_runs", "get_run",
               "read_document", "get_status_board", "list_handoffs", "recall", "list_packs", "list_keel_tools",
               "get_tool", "search_logs", "get_log_stats", "list_agent_destinations"}


def _reporter(settings: Settings):
    """Wrap each MCP tool: log the call (time taken, arguments with secrets redacted), send
    expected problems (unknown agent, wrong stage...) back as readable errors, and turn any
    unexpected failure into an error that names the log line holding the full traceback."""
    log = settings.log

    def _reported(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            start = time.monotonic()
            context = {"agent": kwargs.get("agent") if isinstance(kwargs.get("agent"), str) else None,
                       "run_id": kwargs.get("run_id") if isinstance(kwargs.get("run_id"), int) else None,
                       "caller": "mcp"}
            args_seen = {k: v for k, v in kwargs.items() if k not in ("content", "files", "value")}
            client = _connected_client(settings)
            if client:  # over the remote connector: which app called
                args_seen = {"client": client, **args_seen}
            try:
                result = fn(*args, **kwargs)
            except ServiceError as exc:
                log.warning("mcp", fn.__name__, str(exc), data={"args": args_seen},
                            duration_ms=int((time.monotonic() - start) * 1000), **context)
                raise ToolError(str(exc)) from exc
            except ToolError:
                raise
            except Exception as exc:
                log_id = log.exception("mcp", fn.__name__, exc, data={"args": args_seen},
                                       duration_ms=int((time.monotonic() - start) * 1000), **context)
                ref = f" (log #{log_id}; see the Logs page in the dashboard)" if log_id else ""
                raise ToolError(f"Keel hit an unexpected error in {fn.__name__}: {type(exc).__name__}: {exc}{ref}") from exc
            level = "debug" if fn.__name__ in QUIET_TOOLS else "info"
            log.write(level, "mcp", fn.__name__, f"{fn.__name__} called", data={"args": args_seen},
                      duration_ms=int((time.monotonic() - start) * 1000), **context)
            return result

        return wrapper

    return _reported


def _connected_client(settings: Settings) -> str:
    """The name of the app calling over the remote connector ("" for stdio and local HTTP)."""
    try:
        from mcp.server.auth.middleware.auth_context import get_access_token

        token = get_access_token()
        if token is None:
            return ""
        from .oauth import client_name

        return client_name(settings, token.client_id)
    except Exception:
        return ""


def build_server(settings: Settings | None = None, public_url: str = "") -> MCPServer:
    """The MCP server. With ``public_url`` (the remote connector), it also serves OAuth: every
    request needs a token, and apps sign in with the owner's approval (oauth.py)."""
    service = AgentService(settings, source="mcp")
    _reported = _reporter(service.settings)
    dashboard: dict = {}
    dashboard_lock = threading.Lock()
    auth_kwargs: dict = {}
    provider = None
    if public_url:
        from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions

        from .oauth import SCOPE, KeelOAuthProvider

        base = public_url.rstrip("/")
        provider = KeelOAuthProvider(service.settings, base)
        auth_kwargs = {
            "auth_server_provider": provider,
            "auth": AuthSettings(
                issuer_url=base,
                resource_server_url=f"{base}/mcp",
                client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE],
                                                                      default_scopes=[SCOPE]),
                revocation_options=RevocationOptions(enabled=True),
                required_scopes=[SCOPE],
                validate_token_resource=True,  # refuse tokens issued for another server
            ),
        }
    server = MCPServer(name="keel", title=extensions.app_name(), instructions=INSTRUCTIONS, version=__version__,
                       **auth_kwargs)
    if provider is not None:
        from .oauth import register_routes

        register_routes(server, provider)

    # ------------------------------------------------------------------ discovery
    @server.tool()
    @_reported
    def list_agents() -> list[dict]:
        """List the available specialist agents, what each does, its stages in order, and a guide
        (summary, what to have ready, example requests, time) to answer "what can it do?"."""
        return service.list_agents()

    @server.tool()
    @_reported
    def get_agent(agent: str) -> dict:
        """Get an agent's full instructions (role, principles, workflow) and its stages.

        Args:
            agent: Agent name from list_agents, e.g. "blog-agent".
        """
        return service.get_agent(agent)

    @server.tool()
    @_reported
    def get_orchestrator_guide() -> str:
        """How to route a business goal to one or more specialist agents and brief them."""
        return service.orchestrator_instructions()

    @server.tool()
    @_reported
    def get_business_profile() -> str:
        """The business's profile: what it does, customers, offers, voice and channels."""
        return service.business_profile()

    # ------------------------------------------------------------------ runs
    @server.tool()
    @_reported
    def start_run(agent: str, title: str, brief: str) -> dict:
        """Start a new run of an agent. Returns the run_id and the first stage's instructions.

        Args:
            agent: Agent name, e.g. "blog-agent" or "event-agent".
            title: Short working title, e.g. "How long does onboarding take?".
            brief: The owner's request with all the context they gave (audience, facts, dates, links).
        """
        return service.start_run(agent, title, brief)

    @server.tool()
    @_reported
    def save_stage_output(run_id: int, stage: str, content: str) -> dict:
        """Save the full deliverable for a stage (markdown). Saving again keeps every earlier version.

        Args:
            run_id: The run's id from start_run.
            stage: Stage name, e.g. "clarity".
            content: The complete stage deliverable in markdown.
        """
        return service.save_stage_output(run_id, stage, content)

    @server.tool()
    @_reported
    def approve_stage(run_id: int, stage: str) -> dict:
        """Record that the owner approved a stage. Returns the next stage's instructions, or run_complete.

        Only call this after the owner has said they approve.
        """
        return service.approve_stage(run_id, stage)

    @server.tool()
    @_reported
    def request_revision(run_id: int, stage: str, feedback: str) -> dict:
        """Record the owner's feedback on a stage. Returns the current output and the feedback to revise with.

        Args:
            run_id: The run's id.
            stage: Stage name.
            feedback: The owner's feedback or answers to open questions, in their words.
        """
        return service.request_revision(run_id, stage, feedback)

    @server.tool()
    @_reported
    def get_run(run_id: int) -> dict:
        """A run's brief, stage statuses, documents, and the next stage to work on (to resume a run)."""
        return service.get_run(run_id)

    @server.tool()
    @_reported
    def list_runs(agent: str = "", status: str = "") -> list[dict]:
        """List runs, newest first.

        Args:
            agent: Only runs of this agent (optional).
            status: "active" or "completed" (optional).
        """
        return service.list_runs(agent, status)

    @server.tool()
    @_reported
    def read_document(run_id: int, name: str, version: int = 0) -> dict:
        """Read a document from a run, e.g. "01-clarity.md" or "event-listing.json". version 0 = latest."""
        return service.read_document(run_id, name, version or None)

    @server.tool()
    @_reported
    def save_document(run_id: int, name: str, content: str) -> dict:
        """Save an extra document in a run (notes, research, a revised email...). Plain file name only."""
        return service.save_document(run_id, name, content)

    @server.tool()
    @_reported
    def export_run(run_id: int) -> dict:
        """Write the latest version of every document in a run to a folder of markdown files."""
        return service.export_run(run_id)

    # ------------------------------------------------------------------ packs & building agents
    @server.tool()
    @_reported
    def list_packs() -> dict:
        """Installed agent packs (separate git repos of agents), any problems loading them, and the
        destinations a new agent can be installed into."""
        return service.list_packs()

    @server.tool()
    @_reported
    def add_pack(source: str) -> dict:
        """Install an agent pack from a git URL (cloned with this computer's git login, so private
        repos work) or a folder on this computer (linked, so edits go to that working copy)."""
        return service.add_pack(source)

    @server.tool()
    @_reported
    def update_pack(name: str) -> dict:
        """Pull the latest version of an installed agent pack from its git remote."""
        return service.update_pack(name)

    @server.tool()
    @_reported
    def new_pack(path: str, name: str, title: str = "", description: str = "", author: str = "",
                 license: str = "Proprietary") -> dict:
        """Create a new, empty agent pack (git repository) at a folder path and install it.

        Args:
            path: Folder to create, e.g. "~/Code/acme-agents".
            name: Pack name, lowercase with hyphens, e.g. "acme-agents".
        """
        return service.new_pack(path, name, title, description, author, license)

    @server.tool()
    @_reported
    def sync_pack(name: str, message: str) -> dict:
        """Commit every change in an agent pack and push it to its git remote. Only when the owner asks."""
        return service.sync_pack(name, message)

    @server.tool()
    @_reported
    def validate_agent(name: str, files: dict[str, str]) -> dict:
        """Check a new agent's files without installing it.

        Args:
            name: Agent name (= folder name), e.g. "acme-linkedin-agent".
            files: Relative path -> content, e.g. {"SKILL.md": "...", "stages/01-angle.md": "..."}.
        """
        return service.validate_agent(name, files)

    @server.tool()
    @_reported
    def install_agent(destination: str, name: str, files: dict[str, str], overwrite: bool = False) -> dict:
        """Install an agent's files into "local" (My agents) or an agent pack (see list_packs).

        Args:
            destination: "local" or a pack name.
            name: Agent name (= folder name).
            files: Relative path -> content (SKILL.md, stages/*.md, optional reference/* and examples/*).
            overwrite: Replace an existing agent with this name in the same destination.
        """
        return service.install_agent(destination, name, files, overwrite)

    # ------------------------------------------------------------------ system log
    @server.tool()
    @_reported
    def search_logs(query: str = "", level: str = "", component: str = "", agent: str = "", tool: str = "",
                    run_id: int | None = None, since: str = "", until: str = "", limit: int = 50,
                    include_archived: bool = False, folder: str = "") -> dict:
        """Search Keel's system log: every agent run and stage, hand-off, memory change, tool run,
        pack change, MCP call, dashboard change and error, time-stamped (UTC). Use it when
        something failed or the owner asks "what happened?". Lines with a traceback have "trace".

        Args:
            query: Words that must all appear (message, event, details, traceback); "a phrase" in
                quotes; -word to exclude. Empty for everything.
            level: Lowest level to include: debug, info, warning, error or critical.
            component: agent, orchestrator, handoff, memory, tool, pack, mcp, web, cli, llm or system.
            agent: Only lines about this agent, e.g. "blog-agent".
            tool: Only lines about this tool, e.g. "csv-query".
            run_id: Only lines about this run.
            since: How far back: "30m", "24h", "7d", or a date/time like "2026-12-01".
            until: End of the time range (same formats).
            limit: Most lines to return (newest first, up to 500).
            include_archived: Also search the monthly archives (lines older than the retention period).
            folder: Only what one log folder holds: agents, agents/<agent>, orchestrator, tools,
                tools/<tool>, handoffs, memory, packs, system or errors.
        """
        return service.search_logs(query, level, component, agent, tool, run_id, since, until, limit, include_archived,
                                   folder)

    @server.tool()
    @_reported
    def get_log_stats(since: str = "7d") -> dict:
        """Summarise the system log for a period: lines by level, component and agent, per day, the
        most frequent warnings and errors, and the log folders (one per agent and tool, plus
        orchestrator, handoffs, memory, packs, system, errors) with how long each is kept.
        Good for "is anything going wrong?" and reports.

        Args:
            since: How far back: "24h", "7d", "30d", or a date like "2026-12-01".
        """
        return service.log_stats(since)

    # ------------------------------------------------------------------ tools
    @server.tool()
    @_reported
    def list_keel_tools(agent: str = "") -> dict:
        """Keel's tools (built-in, the owner's own and from packs): what each does, its inputs, effects and
        whether its secrets are set. Pass an agent name to see only the tools that agent uses."""
        return service.list_tools(agent or None)

    @server.tool()
    @_reported
    def get_tool(name: str) -> dict:
        """One tool in full: description, inputs, effects, how to use it well, its files and recent runs."""
        return service.get_tool(name)

    @server.tool()
    @_reported
    def run_tool(name: str, inputs: dict | None = None, confirm: bool = False, run_id: int | None = None) -> dict:
        """Run a Keel tool and return its output.

        Args:
            name: Tool name, e.g. "fetch-page" (see list_keel_tools).
            inputs: The tool's inputs, e.g. {"url": "https://example.com"}.
            confirm: Required for tools with effects "external" (they send or post something). Set it only
                after showing the owner exactly what will be sent and getting a clear yes.
            run_id: The run this is part of, if any (shows on the run's activity log).
        """
        return service.run_tool(name, inputs, confirm, run_id)

    @server.tool()
    @_reported
    def validate_tool(name: str, files: dict[str, str]) -> dict:
        """Check a new tool's files without installing it.

        Args:
            name: Tool name (= folder name), e.g. "acme-crm-lookup".
            files: Relative path -> content, e.g. {"TOOL.md": "...", "tool.py": "..."}.
        """
        return service.validate_tool(name, files)

    @server.tool()
    @_reported
    def install_tool(destination: str, name: str, files: dict[str, str], overwrite: bool = False) -> dict:
        """Install a tool into "local" (My tools) or a pack's tools/ folder (see list_packs).

        Args:
            destination: "local" or a pack name.
            name: Tool name (= folder name).
            files: Relative path -> content (TOOL.md plus any code or data files).
            overwrite: Replace an existing tool with this name in the same destination.
        """
        return service.install_tool(destination, name, files, overwrite)

    # ------------------------------------------------------------------ memory
    @server.tool()
    @_reported
    def remember(agent: str, collection: str, content: str, key: str = "", data: dict | None = None,
                 tags: str = "", run_id: int | None = None) -> dict:
        """Save something an agent should know in future runs.

        Args:
            agent: The agent this memory belongs to (e.g. "blog-agent"). Shared collections such as
                customer-voice are stored for the whole business whichever agent saves them.
            collection: One of the agent's memory collections (see start_run's memory.collections),
                e.g. lessons, published-posts, speakers, customer-voice, insights, offers.
            content: The memory itself, short and self-explanatory, in plain words.
            key: Identifier for collections that have one (e.g. a slug or a person's name);
                saving the same key again replaces the entry.
            data: Optional structured details (JSON object).
            tags: Optional comma-separated tags to help find it later.
            run_id: The run this came from, if any.
        """
        return service.remember(agent, collection, content, key or None, data, tags, run_id)

    @server.tool()
    @_reported
    def recall(agent: str = "", collection: str = "", query: str = "", limit: int = 30) -> list[dict]:
        """Search memory. With agent: that agent's memory plus business-wide memory. query matches words
        in the content, key or tags. Newest first."""
        return service.recall(agent or None, collection or None, query, limit)

    @server.tool()
    @_reported
    def forget(memory_id: int) -> dict:
        """Delete one memory entry (when the owner asks, or it is wrong or out of date)."""
        return service.forget(memory_id)

    # ------------------------------------------------------------------ the board
    @server.tool()
    @_reported
    def get_status_board() -> dict:
        """Everything going on: stages waiting for the owner's review, runs in progress, proposed
        hand-offs between agents, recently completed work, and suggestions for what to do next."""
        return service.status_board()

    @server.tool()
    @_reported
    def list_handoffs(status: str = "proposed") -> list[dict]:
        """List hand-offs (work proposed for an agent). status: proposed | started | dismissed | "" for all."""
        return service.list_handoffs(status)

    @server.tool()
    @_reported
    def hand_off(agent: str, title: str, brief: str, why: str = "", from_run_id: int | None = None) -> dict:
        """Propose work for an agent without starting it yet (it goes on the board).

        Args:
            agent: Agent that should do it, e.g. "offer-agent" or "blog-agent".
            title: Short title of the piece of work.
            brief: Everything the agent needs to start: goal, audience, facts, quotes, constraints.
            why: Why this matters now.
            from_run_id: The run this came out of, if any.
        """
        return service.hand_off(agent, title, brief, why, from_run_id)

    @server.tool()
    @_reported
    def start_handoff(handoff_id: int) -> dict:
        """Start a proposed hand-off: creates the agent's run with the hand-off brief and returns
        the same as start_run (instructions, business profile, first stage) plus the source run."""
        return service.start_handoff(handoff_id)

    @server.tool()
    @_reported
    def dismiss_handoff(handoff_id: int, reason: str = "") -> dict:
        """Drop a proposed hand-off the owner doesn't want."""
        return service.dismiss_handoff(handoff_id, reason)

    @server.tool()
    @_reported
    def save_business_profile(content: str) -> dict:
        """Replace the business profile (markdown) that every agent reads: the business, customers,
        offers, voice, channels. Show the owner the text and get their OK before saving."""
        return service.save_business_profile(content)

    @server.tool()
    def open_dashboard(page: str = "") -> dict:
        """Open the Keel dashboard in the owner's browser (runs, agents, skill editor).

        Args:
            page: Optional page: "runs", "runs/<run_id>", or "" for the agent overview.
        """
        from .web.server import start_server

        if paths.server_mode():
            url = f"{paths.public_url()}/#/{page.strip('/')}" if page else paths.public_url()
            return {"url": url, "opened": False, "note": "Give the owner this link (it asks for the dashboard password)."}
        with dashboard_lock:
            if "url" not in dashboard:
                dashboard["httpd"], dashboard["url"] = start_server(service.settings)
        url = f"{dashboard['url']}/#/{page.strip('/')}" if page else dashboard["url"]
        opened = paths.open_url(url)
        return {"url": url, "opened": opened, "note": "Give the owner this link too. The dashboard runs while Claude Desktop keeps this server open."}

    # ------------------------------------------------------------------ prompts
    # One prompt per agent: in Claude Desktop they appear in the "+" menu under this server.
    for agent in service.list_agents():
        _add_agent_prompt(server, agent)

    extensions.register_mcp(server, service.settings, _reported)

    @server.prompt(name="business-orchestrator", title="Business Orchestrator",
                   description="Describe a goal; Claude picks the right agent(s) and runs them with you.")
    def orchestrator_prompt(goal: str) -> str:
        return (
            f"My goal: {goal}\n\nUse the keel tools. First call get_orchestrator_guide and list_agents, "
            "decide which agent(s) fit, confirm the plan with me in one or two sentences, then start_run and work "
            "through each stage with my review."
        )

    @server.prompt(name="set-up-business-profile", title="Set up my business profile",
                   description="Claude interviews you and fills in the business profile every agent reads.")
    def profile_prompt(website: str = "") -> str:
        site = f"\n\nOur website: {website}" if website.strip() else ""
        return (
            f"Help me fill in my Keel business profile by interviewing me.{site}\n\nUse the keel tools: call "
            "get_orchestrator_guide and follow its section \"Filling in the business profile\". Ask me one "
            "question at a time, show me the full draft, and only call save_business_profile once I say it's right."
        )

    return server


def _add_agent_prompt(server: MCPServer, agent: dict) -> None:
    def prompt(brief: str) -> str:
        return (
            f"Run the {agent['title']} ({agent['name']}) with me.\n\nMy brief: {brief}\n\n"
            f"Use the keel tools: call start_run with agent=\"{agent['name']}\", then do one stage at a time, "
            "save each with save_stage_output, and wait for my approval or feedback before moving on."
        )

    server.prompt(name=agent["name"], title=agent["title"], description=agent["guide"]["summary"][:300])(prompt)


def main() -> None:
    if paths.app_mode():
        paths.seed_home()
    settings = Settings()
    start_logging(settings, "mcp")
    build_server(settings).run("stdio")


def run_http(settings: Settings, port: int = 8766, public_url: str = "") -> None:
    """Serve MCP over HTTP on 127.0.0.1. With ``public_url`` it is the remote connector: put HTTPS in
    front (Caddy on a cloud server, or a tunnel; see `keel share`) and every call needs a token."""
    from mcp.server.transport_security import TransportSecuritySettings

    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
    if public_url:
        from urllib.parse import urlparse

        public = urlparse(public_url)
        hosts += [public.netloc, f"{public.hostname}:*"]
        origins += [f"{public.scheme}://{public.netloc}"]
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                         allowed_origins=origins)
    build_server(settings, public_url=public_url).run("streamable-http", host="127.0.0.1", port=port,
                                                      transport_security=security)


def start_logging(settings: Settings, process: str) -> None:
    """Catch unexpected errors, record the start, and keep log retention applied while serving."""
    from . import logs

    log = logs.install(settings, process)
    log.info("system", "server_started", f"Keel {process} server started", data={"database": settings.store().backend})
    logs.start_maintenance(settings)
    extensions.on_start(settings, process)


if __name__ == "__main__":
    main()
