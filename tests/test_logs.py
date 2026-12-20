import gzip
import json
import time
import threading
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

from keel import cli, logs
from keel.config import Settings
from keel.service import AgentService, ServiceError
from keel.web.server import Api, make_handler


def old_line(store, days: float, message: str = "old", level: str = "info", **kw):
    return store.write_log(ts=datetime.now(timezone.utc) - timedelta(days=days), level=level,
                           severity=logs.LEVELS[level], component=kw.pop("component", "cli"), event=kw.pop("event", "old"),
                           message=message, **kw)


# ---------------------------------------------------------------------------- writing and searching
def test_write_and_search_with_filters(store_settings):
    s = store_settings
    log, store = s.log, s.store()
    log.info("agent", "run_started", "Started blog post about pricing", agent="blog-agent", run_id=7)
    log.warning("tool", "tool_slow", "csv-query took a while", tool="csv-query", duration_ms=4200)
    log.error("agent", "routing_failed", "No agent for newsletters", agent="business-orchestrator")
    old_line(store, 3, "three days ago")

    def search(**kw):
        return store.search_logs(**logs.build_filters(**kw))

    rows, total = search()
    assert total == 4 and rows[0]["id"] > rows[-1]["id"]  # newest first
    assert search(q="pricing")[1] == 1
    assert search(q='"blog post"')[1] == 1 and search(q='"post blog"')[1] == 0
    assert search(q="agent -pricing")[1] == 1  # the orchestrator line ("agent" is in its message)
    assert search(level="warning")[1] == 2
    assert search(level="error")[0][0]["component"] == "orchestrator"  # the orchestrator is its own part
    assert search(agent="blog-agent")[0][0]["run_id"] == 7
    assert search(run_id=7)[1] == 1 and search(tool="csv-query")[0][0]["duration_ms"] == 4200
    assert search(since="24h")[1] == 3 and search(until="1d")[1] == 1
    assert search(since=(datetime.now(timezone.utc) - timedelta(days=4)).date().isoformat())[1] == 4
    run_started = search(event="run_started")[0][0]["id"]
    assert [r["event"] for r in store.logs_after(run_started)] == ["tool_slow", "routing_failed", "old"]

    stats = store.log_stats(since=logs.parse_when("7d"))
    assert {r["level"]: r["n"] for r in stats["by_level"]} == {"info": 2, "warning": 1, "error": 1}
    assert stats["top_problems"][0]["n"] == 1 and len(stats["per_day"]) == 2
    assert {r["agent"] for r in stats["by_agent"]} == {"blog-agent", "business-orchestrator"}


def test_level_threshold_and_parse_when(settings):
    settings.log_level = "warning"
    assert settings.log.info("cli", "noise", "not kept") is None
    assert settings.log.warning("cli", "kept", "kept") is not None
    assert settings.store().search_logs()[1] == 1
    assert logs.parse_when("30m") < datetime.now(timezone.utc) - timedelta(minutes=29)
    assert logs.parse_when("2026-12-01").tzinfo is not None
    with pytest.raises(ValueError):
        logs.parse_when("yesterday-ish")
    with pytest.raises(ValueError):
        logs.build_filters(level="loud")


def test_secrets_never_reach_the_log(settings, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("KEEL_HOME", str(home))
    (home / "secrets.env").write_text("ACME_KEY=supersecretvalue123\n")
    log_id = settings.log.error(
        "tool", "call_failed",
        "Bearer abcdefghijklmnop failed for supersecretvalue123 at postgresql://keel:hunter22@db/keel "
        "with sk-ant-api03-abcdefghijkl and https://hooks.slack.com/services/T0/B0/xyz",
        data={"api_key": "k-123456", "password": "pw", "headers": {"Authorization": "Bearer zzzzzzzzzz"},
              "max_tokens": 100, "note": "uses ghp_abcdefghijklmnopqrstuvwxyz0123"})
    row = settings.store().get_log(log_id)
    text = json.dumps(row) + "".join(p.read_text() for p in settings.logs_dir.rglob("*.jsonl"))
    assert "call_failed" in (settings.logs_dir / "errors" / f"{row['ts'][:10]}.jsonl").read_text()
    for secret in ("abcdefghijklmnop", "supersecretvalue123", "hunter22", "sk-ant-api03", "hooks.slack.com/services/T0",
                   "k-123456", '"pw"', "zzzzzzzzzz", "ghp_abc"):
        assert secret not in text, secret
    data = json.loads(row["data"])
    assert data["max_tokens"] == 100 and data["api_key"] == "[redacted]"
    assert "postgresql://keel:[redacted]@db/keel" in row["message"]


def test_logging_never_raises_and_falls_back_to_the_file(tmp_path):
    s = Settings(database_url=f"sqlite:///{tmp_path / 'missing' / 'dir' / 'x.db'}", logs_dir=tmp_path / "logs")
    s.store = lambda: (_ for _ in ()).throw(RuntimeError("database is down"))  # type: ignore[method-assign]
    assert s.log.error("system", "boom", "still recorded") is None
    line = json.loads(next((tmp_path / "logs" / "system").glob("*.jsonl")).read_text().splitlines()[-1])
    assert line["event"] == "boom" and "database is down" in line["db_error"]


def test_tracebacks_are_kept(settings):
    try:
        {}["missing"]
    except KeyError as exc:
        log_id = settings.log.exception("agent", "stage_failed", exc, agent="event-agent")
    row = settings.store().get_log(log_id)
    assert row["level"] == "error" and "KeyError" in row["trace"] and "test_logs.py" in row["trace"]
    with pytest.raises(ZeroDivisionError):
        with settings.log.timed("llm", "complete", agent="event-agent"):
            1 / 0
    assert settings.store().search_logs(**logs.build_filters(q="ZeroDivisionError"))[0][0]["event"] == "complete_failed"


# ---------------------------------------------------------------------------- retention, archives, backups
def test_prune_archives_by_month_and_expires_old_archives(store_settings):
    s = store_settings
    store = s.store()
    old_line(store, 100, "a hundred days ago", level="error", agent="blog-agent")
    old_line(store, 130, "older still")
    old_line(store, 900, "ancient")
    s.log.info("cli", "fresh", "today")
    result = logs.prune(s)
    assert result["archived"] == 3 and not result["skipped"]
    assert store.search_logs()[1] == 2  # today's line + the "logs_pruned" note
    paths = logs.archives(s)
    assert paths and all(logs.MONTH_RE.match(p.name) and p.parent.name == "system" for p in paths)  # cli lines → system/
    assert result["deleted_archives"] and "ancient" not in "".join(gzip.open(p, "rt").read() for p in logs.archives(s))
    found = logs.search_archives(s, logs.build_filters(q="hundred", level="error"))
    assert len(found) == 1 and found[0]["archived"] and found[0]["agent"] == "blog-agent"
    assert logs.search_archives(s, logs.build_filters(since="90d")) == []
    # pruning again adds nothing; archive files are appended, not replaced
    old_line(store, 101, "another old one")
    assert logs.prune(s)["archived"] == 1
    assert len(logs.search_archives(s, logs.build_filters())) == 3
    assert logs.search_archives(s, logs.build_filters(q="another"))[0]["message"] == "another old one"
    assert logs.maybe_prune(s) is None  # ran just now
    # retention 0 keeps everything in the database
    old_line(store, 400, "kept forever")
    assert logs.prune(s, retention_days=0)["archived"] == 0


def test_backup_zip_holds_everything_and_rotates(settings):
    old_line(settings.store(), 200, "archived line")
    logs.prune(settings)
    settings.log.info("cli", "now", "live line")
    settings.log_backups_keep = 2
    infos = []
    for i in range(3):
        info = logs.backup(settings)
        infos.append(info)
        # backups are named by the second
        (settings.logs_dir / "backups" / info["name"]).rename(settings.logs_dir / "backups" / f"keel-logs-2026010{i}-000000.zip")
    logs.backup(settings)
    assert len(list((settings.logs_dir / "backups").iterdir())) == 2
    newest = max((settings.logs_dir / "backups").iterdir())
    with zipfile.ZipFile(newest) as zf:
        names = zf.namelist()
        assert "database-logs.jsonl" in names and "manifest.json" in names
        assert any(n.startswith("logs/archive/system/") for n in names) and "logs/system/" + datetime.now(timezone.utc).strftime("%Y-%m-%d.jsonl") in names
        assert "live line" in zf.read("database-logs.jsonl").decode()


def test_export_csv_and_jsonl(settings):
    settings.log.info("tool", "tool_run", 'commas, "quotes" and\nnew lines', tool="csv-query")
    rows, _ = settings.store().search_logs()
    import csv
    import io

    parsed = list(csv.DictReader(io.StringIO(logs.export_text(rows, "csv"))))
    assert parsed[0]["message"] == 'commas, "quotes" and\nnew lines' and parsed[0]["tool"] == "csv-query"
    assert json.loads(logs.export_text(rows, "jsonl").splitlines()[0])["event"] == "tool_run"


def test_download_paths_are_checked(settings):
    with pytest.raises(ValueError):
        logs.download_path(settings, "file", "../../secrets.env")
    with pytest.raises(ValueError):
        logs.download_path(settings, "archive", "keel-logs-2026-01.jsonl.gz")  # does not exist


# ---------------------------------------------------------------------------- the folder tree
def test_lines_land_in_their_folders(settings):
    log = settings.log
    log.info("agent", "run_started", "blog run", agent="blog-agent", run_id=1)
    log.info("llm", "stage_generated", "wrote it", agent="blog-agent", run_id=1)
    log.info("agent", "run_started", "routing", agent="business-orchestrator")
    log.error("tool", "tool_failed", "csv broke", tool="csv-query")
    log.info("tool", "secret_set", "Secret X saved")
    log.info("handoff", "handoff_proposed", "to events")
    log.info("memory", "memory_saved", "remembered")
    log.warning("pack", "pack_added", "added with problems")
    log.info("mcp", "start_run", "called")
    log.info("web", "POST /api/profile", "saved")
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d") + ".jsonl"
    expected = {"agents/blog-agent": 2, "orchestrator": 1, "tools/csv-query": 1, "tools/_other": 1, "handoffs": 1,
                "memory": 1, "packs": 1, "system": 2, "errors": 2}
    for folder, n in expected.items():
        lines = (settings.logs_dir / folder / day).read_text().splitlines()
        assert len(lines) == n, folder
        # the folder filter in search selects exactly what the folder holds
        assert settings.store().search_logs(**logs.build_filters(folder=folder))[1] == n, folder
        assert all(json.loads(x)["id"] for x in lines)
    assert settings.store().search_logs(**logs.build_filters(folder="agents"))[1] == 2
    assert settings.store().search_logs(**logs.build_filters(folder="tools"))[1] == 2
    info = {f["folder"]: f for f in logs.folders_info(settings)}
    assert info["agents/blog-agent"]["days"][0]["path"] == f"agents/blog-agent/{day}"
    assert info["errors"]["about"].startswith("Every warning")
    with pytest.raises(ValueError):
        logs.build_filters(folder="../secrets")
    assert logs.folder_for({"component": "agent", "agent": "../../etc"}) == "agents/etc"


def test_per_folder_retention(settings):
    settings.log_folder_retention = "tools=30,errors=365,agents/blog-agent=10"
    store = settings.store()
    old_line(store, 40, "tool call", component="tool", tool="csv-query")             # tools: 30 days → archived
    old_line(store, 40, "tool failure", level="error", component="tool", tool="csv-query")  # errors kept a year
    old_line(store, 20, "blog stage", component="agent", agent="blog-agent")          # blog agent: 10 days → archived
    old_line(store, 20, "event stage", component="agent", agent="event-agent")        # default 90 → kept
    old_line(store, 100, "event old", component="agent", agent="event-agent")         # past 90 → archived
    old_day = (datetime.now(timezone.utc) - timedelta(days=45)).strftime("%Y-%m-%d")
    for folder in ("tools/csv-query", "agents/event-agent"):
        (settings.logs_dir / folder).mkdir(parents=True)
        (settings.logs_dir / folder / f"{old_day}.jsonl").write_text("{}\n")
    assert logs.retention_for(settings, "tools/csv-query") == 30
    assert logs.retention_for(settings, "agents/blog-agent") == 10 and logs.retention_for(settings, "agents/x") == 90
    result = logs.prune(settings)
    assert result["archived"] == 3 and result["deleted_day_files"] == 1  # the tools day file (45 > 30); events kept
    left = {r["message"] for r in store.search_logs()[0]}
    assert {"tool failure", "event stage"} <= left and not {"tool call", "blog stage", "event old"} & left
    archived = {logs._rel(p, logs.archive_dir(settings)).rsplit("/", 1)[0] for p in logs.archives(settings)}
    assert archived == {"tools/csv-query", "agents/blog-agent", "agents/event-agent"}
    assert (settings.logs_dir / "agents/event-agent" / f"{old_day}.jsonl").exists()
    found = logs.search_archives(settings, logs.build_filters(folder="agents/blog-agent"))
    assert [r["message"] for r in found] == ["blog stage"]


def test_folder_zip(settings):
    settings.log.info("agent", "run_started", "today", agent="blog-agent")
    old_line(settings.store(), 120, "long ago", component="agent", agent="blog-agent")
    logs.prune(settings)
    data, name = logs.folder_zip(settings, "agents/blog-agent")
    assert name.startswith("keel-logs-agents-blog-agent-")
    with zipfile.ZipFile(__import__("io").BytesIO(data)) as zf:
        names = zf.namelist()
    assert any(n.startswith("agents/blog-agent/") for n in names) and any(n.startswith("archive/agents/blog-agent/") for n in names)
    data, _ = logs.folder_zip(settings, "agents/blog-agent", since=logs.parse_when("7d"))
    with zipfile.ZipFile(__import__("io").BytesIO(data)) as zf:
        assert not any(n.startswith("archive/") for n in zf.namelist())


# ---------------------------------------------------------------------------- what gets logged
def test_service_logs_runs_handoffs_memory_and_tools(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("KEEL_HOME", str(tmp_path / "home"))
    svc = AgentService(settings, source="mcp")
    r = svc.start_run("blog-agent", "Pricing post", "Write about pricing")
    stage = r["next_stage"]["stage"]
    svc.save_stage_output(r["run_id"], stage, "# Clarity")
    svc.request_revision(r["run_id"], stage, "Shorter please")
    svc.approve_stage(r["run_id"], stage)
    svc.hand_off("event-agent", "Pricing webinar", "Run a webinar", from_run_id=r["run_id"])
    with pytest.raises(ServiceError):
        svc.run_tool("fetch-page", {"url": "ftp://example.com"}, run_id=r["run_id"])
    svc.set_secret("ACME_TOKEN", "value-that-must-not-appear")
    events = [x["event"] for x in reversed(settings.store().search_logs(limit=50, run_id=r["run_id"])[0])]
    assert events == ["run_started", "stage_saved", "revision_requested", "stage_approved", "handoff_proposed",
                      "tool_failed"], events
    failed = settings.store().search_logs(**logs.build_filters(level="error"))[0][0]
    assert failed["tool"] == "fetch-page" and failed["caller"] == "mcp"
    rows, _ = settings.store().search_logs(**logs.build_filters(q="ACME_TOKEN"))
    assert rows[0]["event"] == "secret_set" and "value-that-must-not-appear" not in json.dumps(rows)
    found = svc.search_logs(query="webinar", agent="event-agent")
    assert found["total"] == 1 and found["lines"][0]["event"] == "handoff_proposed"
    assert svc.log_stats("1d")["by_level"]
    with pytest.raises(ServiceError):
        svc.search_logs(since="whenever")


def test_mcp_calls_are_logged_and_crashes_name_the_log_line(settings):
    from mcp.server.mcpserver.exceptions import ToolError

    from keel.mcp_server import _reporter

    reported = _reporter(settings)

    @reported
    def approve_stage(run_id: int, stage: str):
        raise ServiceError("No run #99")

    @reported
    def get_status_board():
        raise RuntimeError("database exploded")

    @reported
    def hand_off(agent: str):
        return {"ok": True}

    with pytest.raises(ToolError, match="No run #99"):
        approve_stage(run_id=99, stage="x")
    with pytest.raises(ToolError, match=r"log #\d+") as exc:
        get_status_board()
    assert hand_off(agent="event-agent") == {"ok": True}
    log_id = int(str(exc.value).split("log #")[1].split(";")[0])
    crash = settings.store().get_log(log_id)
    assert crash["component"] == "mcp" and crash["event"] == "get_status_board" and "RuntimeError" in crash["trace"]
    rows = {r["event"]: r for r in settings.store().search_logs(limit=10)[0]}
    assert rows["approve_stage"]["level"] == "warning" and rows["approve_stage"]["run_id"] == 99
    assert rows["hand_off"]["level"] == "info" and rows["hand_off"]["agent"] == "event-agent"


def test_pipeline_logs_generation(settings, tmp_path):
    class FakeLLM:
        def complete(self, system: str, prompt: str) -> str:
            return "# Done\n\nA deliverable."

    from keel.pipeline import AgentRunner
    from keel.skills import load_skill
    from keel.workspace import RunWorkspace

    agent = load_skill(settings.skills_dir / "daily-check-in")
    ws = RunWorkspace.create(settings.store(), agent.name, "Check-in", "cli")
    AgentRunner(agent, FakeLLM(), settings, notify=lambda _: None).run(ws)
    events = [r["event"] for r in settings.store().search_logs(run_id=ws.run_id, limit=50)[0]]
    assert events.count("stage_generated") == len(agent.stages) and "run_completed" in events
    assert settings.store().search_logs(**logs.build_filters(component="llm"))[0][0]["duration_ms"] is not None


# ---------------------------------------------------------------------------- dashboard and CLI
@pytest.fixture
def http(settings):
    api = Api(settings)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(api))
    httpd.quiet = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                     method="GET" if body is None else "POST",
                                     headers={"Content-Type": "application/json"} if body is not None else {})
        with urllib.request.urlopen(req) as res:
            raw = res.read()
            ctype = res.headers.get_content_type()
            body = json.loads(raw) if ctype == "application/json" else raw.decode() if ctype.startswith("text/") else raw
            return body, res.headers

    yield api, call
    httpd.shutdown()


def test_logs_api(http, settings):
    api, call = http
    settings.log.error("tool", "tool_failed", "csv-query could not read the file", tool="csv-query")
    old_line(settings.store(), 120, "from last autumn")
    found, _ = call("/api/logs?q=csv&level=warning&since=7d")
    assert found["total"] == 1 and found["items"][0]["tool"] == "csv-query"
    one, _ = call(f"/api/logs/{found['items'][0]['id']}")
    assert one["message"].startswith("csv-query")
    stats, _ = call("/api/logs/stats?since=7d")
    assert "blog-agent" in stats["agents"] and stats["maintenance"]["retention_days"] == 90
    text, headers = call("/api/logs/export.csv?since=all")
    assert "attachment" in headers["Content-Disposition"] and "from last autumn" in text
    pruned, _ = call("/api/logs/prune", {})
    assert pruned["archived"] == 1
    archived, _ = call("/api/logs?q=autumn&since=all&archived=1")
    assert archived["total"] == 0 and archived["archived"][0]["message"] == "from last autumn"
    backup, _ = call("/api/logs/backup", {})
    assert "path" not in backup and backup["name"].endswith(".zip")
    raw, headers = call(f"/api/logs/download/backup/{backup['name']}")
    assert "attachment" in headers["Content-Disposition"] and raw[:2] == b"PK"
    tail, _ = call(f"/api/logs/tail?after={found['items'][0]['id']}")
    assert any(r["event"] == "logs_backed_up" for r in tail["items"])
    with pytest.raises(urllib.error.HTTPError) as exc:
        call("/api/logs?since=sometime")
    assert exc.value.code == 400
    with pytest.raises(urllib.error.HTTPError) as exc:
        call("/api/logs/download/file/..%2F..%2Fsecrets.env")
    assert exc.value.code == 404
    folders, _ = call("/api/logs/folders")
    tools = next(f for f in folders["folders"] if f["folder"] == "tools/csv-query")
    raw, _ = call("/api/logs/download/file/" + tools["days"][0]["path"])
    assert "csv-query could not read the file" in (raw if isinstance(raw, str) else raw.decode())
    raw, headers = call("/api/logs/folder.zip?folder=tools/csv-query&since=7d")
    assert raw[:2] == b"PK" and "keel-logs-tools-csv-query" in headers["Content-Disposition"]
    # The tool error, and the bad request above. The server logs a request just after answering it,
    # so give that line a moment to land.
    for _ in range(40):
        by_folder, _ = call("/api/logs?folder=errors&since=7d")
        if by_folder["total"] >= 2:
            break
        time.sleep(0.05)
    assert {r["level"] for r in by_folder["items"]} == {"error", "warning"} and by_folder["total"] == 2
    with pytest.raises(urllib.error.HTTPError) as exc:
        call("/api/logs/folder.zip?folder=../../etc")
    assert exc.value.code == 400


def test_dashboard_crashes_are_logged_with_a_traceback(http, settings, monkeypatch):
    api, call = http
    monkeypatch.setattr(api, "list_skills", lambda: 1 / 0)
    with pytest.raises(urllib.error.HTTPError) as exc:
        call("/api/skills")
    body = json.loads(exc.value.read())
    assert exc.value.code == 500 and body["log_id"]
    row = settings.store().get_log(body["log_id"])
    assert row["component"] == "web" and "ZeroDivisionError" in row["trace"]


def test_cli_logs_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KEEL_DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    monkeypatch.setenv("KEEL_LOGS_DIR", str(tmp_path / "logs"))
    s = Settings()
    s.log.error("tool", "tool_failed", "slack-notify needs SLACK_WEBHOOK_URL", tool="slack-notify")
    old_line(s.store(), 95, "old enough to archive")
    assert cli.main(["logs", "search", "slack", "--level", "error"]) == 0
    assert "slack-notify needs" in capsys.readouterr().out
    assert cli.main(["logs", "stats", "--since", "30d"]) == 0
    assert "Most frequent warnings and errors" in capsys.readouterr().out
    out = tmp_path / "report.csv"
    assert cli.main(["logs", "export", "--since", "all", "--out", str(out)]) == 0
    assert "old enough to archive" in out.read_text()
    assert cli.main(["logs", "prune"]) == 0 and "Archived 1" in capsys.readouterr().out
    assert cli.main(["logs", "search", "archive", "--since", "200d", "--archived"]) == 0
    assert "(archived)" in capsys.readouterr().out
    assert cli.main(["logs", "backup", "--to", str(tmp_path / "bk")]) == 0
    assert list((tmp_path / "bk").glob("keel-logs-*.zip"))
    assert cli.main(["logs", "show", "1"]) == 0 and "tool_failed" in capsys.readouterr().out
    assert cli.main(["logs", "folders"]) == 0
    out_text = capsys.readouterr().out
    assert "tools/slack-notify/" in out_text and "errors/" in out_text
    assert cli.main(["logs", "zip", "tools/slack-notify", "--out", str(tmp_path / "t.zip")]) == 0
    assert zipfile.is_zipfile(tmp_path / "t.zip")
    assert cli.main(["logs", "search", "--folder", "errors", "--since", "1d"]) == 0
    assert "slack-notify needs" in capsys.readouterr().out
    assert cli.main(["logs", "search", "--since", "nonsense"]) == 2


def test_keel_logs_skill_matches_the_code():
    """The skill Claude uses to read logs must name every folder and the real MCP actions and CLI commands."""
    from conftest import SKILLS

    from keel.skills import parse_frontmatter

    text = (SKILLS / "keel-logs" / "SKILL.md").read_text()
    meta, body = parse_frontmatter(text)
    assert meta["name"] == "keel-logs" and len(meta["description"]) <= 1024 and "agent" not in meta
    reference = (SKILLS / "keel-logs" / "reference" / "log-reference.md").read_text()
    for folder in logs.FOLDERS:
        assert f"`{folder}" in body and f"**{folder}" in reference, folder
    for action in ("search_logs", "get_log_stats"):
        assert action in body
    commands = cli.build_parser()._subparsers._group_actions[0].choices["logs"]._subparsers._group_actions[0].choices
    listed = body.split("`keel logs ")[1].split("`")[0].split("|")  # `keel logs search|tail|...`
    assert sorted(listed) == sorted(commands)
