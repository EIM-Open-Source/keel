"""Packs: agents and tools that live in their own git repository (open source or private).

A pack is a folder — normally a git repo — laid out like this::

    acme-agents/
      agent-pack.yaml          # name, title, description, version, author, license
      skills/                  # agents (optional)
        acme-linkedin-agent/
          SKILL.md             # same format as the built-in agents
          stages/01-....md
      tools/                   # tools (optional)
        acme-crm-lookup/
          TOOL.md              # same format as the built-in tools (see tools.py)
          tool.py
      README.md

Packs are installed into the packs folder (``<home>/packs``, git-ignored in this repo) either
as a git clone (``add_pack("git@github.com:acme/acme-agents.git")``) or as a link to a working
copy on disk (``add_pack("/path/to/acme-agents")``). Their agents then appear next to the
built-in ones. Cloning uses the computer's own git credentials, so private repos work without
this project ever seeing a token.

Runs, memory and the board stay in the local database: a pack only holds agent and tool definitions.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

PACK_FILE = "agent-pack.yaml"
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
LOCAL = "local"


class PackError(ValueError):
    """A problem the person can fix (bad URL, missing manifest, name clash...)."""


@dataclass
class Pack:
    name: str
    title: str
    path: Path
    description: str = ""
    version: str = ""
    author: str = ""
    license: str = ""
    linked: bool = False  # a link to a working copy elsewhere (edits go straight to that repo)
    meta: dict = field(default_factory=dict)

    @property
    def skills_dir(self) -> Path:
        return self.path / "skills"

    @property
    def tools_dir(self) -> Path:
        return self.path / "tools"

    def info(self) -> dict:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "license": self.license,
            "path": str(self.path.resolve()),
            "linked": self.linked,
            "agents": sorted(p.parent.name for p in self.skills_dir.glob("*/SKILL.md")),
            "tools": sorted(p.parent.name for p in self.tools_dir.glob("*/TOOL.md")),
            "git": git_status(self.path),
        }


# ---------------------------------------------------------------------------- git
def _git(args: list[str], cwd: Path | None = None, timeout: int = 120) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}  # never hang waiting for a password
    try:
        result = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True,
                                timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError as exc:
        raise PackError("git is not installed on this computer (on a Mac: run `xcode-select --install`).") from exc
    except subprocess.TimeoutExpired as exc:
        raise PackError(f"git {args[0]} took too long; check your network and git access.") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise PackError(f"git {args[0]} failed: {detail[-1] if detail else 'unknown error'}")
    return result.stdout.strip()


def git_status(path: Path) -> dict | None:
    if not (path / ".git").exists():
        return None
    try:
        branch = _git(["symbolic-ref", "--short", "-q", "HEAD"], path, 15)  # works before the first commit too
        changes = [l for l in _git(["status", "--porcelain"], path, 15).splitlines() if l.strip()]
        try:
            remote = _git(["remote", "get-url", "origin"], path, 15)
        except PackError:
            remote = ""
        return {"branch": branch, "remote": _redact(remote), "changed_files": len(changes)}
    except PackError as exc:
        return {"error": str(exc)}


def _redact(url: str) -> str:
    """Never show credentials embedded in an https URL."""
    return re.sub(r"(https?://)[^/@]+@", r"\1", url)


def _looks_like_git_url(source: str) -> bool:
    return bool(re.match(r"^(https?://|ssh://|git@|file://)", source)) or source.endswith(".git")


# ---------------------------------------------------------------------------- packs
def load_pack(path: Path) -> Pack:
    path = Path(path)
    manifest = path / PACK_FILE
    if not manifest.exists():
        raise PackError(f"{path} has no {PACK_FILE}; is it an agent pack? (see docs/agent-packs.md)")
    try:
        meta = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise PackError(f"{manifest} is not valid YAML: {exc}") from exc
    name = str(meta.get("name", ""))
    if not NAME_RE.match(name):
        raise PackError(f"{manifest}: 'name' must be lowercase words with hyphens, e.g. acme-agents")
    if name == LOCAL:
        raise PackError(f"{manifest}: 'local' is reserved")
    if not (path / "skills").is_dir() and not (path / "tools").is_dir():
        raise PackError(f"{path} has no skills/ or tools/ folder")
    return Pack(
        name=name,
        title=str(meta.get("title") or name),
        path=path,
        description=str(meta.get("description", "")),
        version=str(meta.get("version", "")),
        author=str(meta.get("author", "")),
        license=str(meta.get("license", "")),
        linked=path.is_symlink(),
        meta=meta,
    )


def list_packs(packs_dir: Path) -> tuple[list[Pack], list[str]]:
    """Valid packs in ``packs_dir`` (sorted by name) and problems with any that aren't."""
    packs, problems = [], []
    if not packs_dir.is_dir():
        return packs, problems
    for entry in sorted(packs_dir.iterdir()):
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        try:
            pack = load_pack(entry)
        except PackError as exc:
            problems.append(str(exc))
            continue
        if pack.name != entry.name:
            problems.append(f"{entry}: folder name must match the pack name {pack.name!r}")
            continue
        packs.append(pack)
    return packs, problems


def get_pack(packs_dir: Path, name: str) -> Pack:
    for pack in list_packs(packs_dir)[0]:
        if pack.name == name:
            return pack
    raise PackError(f"No pack named {name!r}. Installed: {', '.join(p.name for p in list_packs(packs_dir)[0]) or 'none'}")


def add_pack(packs_dir: Path, source: str, link: bool | None = None) -> Pack:
    """Install a pack from a git URL (clone) or a folder on disk (link by default)."""
    packs_dir.mkdir(parents=True, exist_ok=True)
    source = source.strip()
    if not source:
        raise PackError("Give a git URL or a folder path")
    local = Path(source).expanduser()
    if not _looks_like_git_url(source) and local.is_dir():
        pack = load_pack(local)
        target = packs_dir / pack.name
        if target.exists() or target.is_symlink():
            raise PackError(f"A pack named {pack.name!r} is already installed")
        if link is False:
            shutil.copytree(local, target, symlinks=True)
        else:
            target.symlink_to(local.resolve(), target_is_directory=True)
        return load_pack(target)
    if not _looks_like_git_url(source):
        raise PackError(f"{source} is neither a folder nor a git URL")
    tmp = packs_dir / f".cloning-{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        _git(["clone", "--quiet", source, str(tmp)], timeout=300)
        if not (tmp / PACK_FILE).exists():
            raise PackError(f"{_redact(source)} has no {PACK_FILE} on its default branch — is it an agent pack, "
                            "and has it been pushed? (see docs/agent-packs.md)")
        pack = load_pack(tmp)
        target = packs_dir / pack.name
        if target.exists() or target.is_symlink():
            raise PackError(f"A pack named {pack.name!r} is already installed; use update instead")
        tmp.rename(target)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return load_pack(target)


def update_pack(packs_dir: Path, name: str) -> str:
    pack = get_pack(packs_dir, name)
    if not (pack.path / ".git").exists():
        raise PackError(f"{name} is not a git repository, so there is nothing to pull")
    return _git(["pull", "--ff-only"], pack.path, 300) or "Already up to date."


def remove_pack(packs_dir: Path, name: str, force: bool = False) -> str:
    pack = get_pack(packs_dir, name)
    if pack.path.is_symlink():
        pack.path.unlink()  # the working copy it points to is left alone
        return f"Unlinked {name} (its folder was not touched)"
    status = git_status(pack.path) or {}
    if status.get("changed_files") and not force:
        raise PackError(f"{name} has {status['changed_files']} uncommitted change(s); sync or pass force to delete them")
    shutil.rmtree(pack.path)
    return f"Removed {name}"


def sync_pack(packs_dir: Path, name: str, message: str) -> str:
    """Commit everything in the pack, pull (rebase) and push to its remote."""
    pack = get_pack(packs_dir, name)
    path = pack.path.resolve()
    if not (path / ".git").exists():
        raise PackError(f"{name} is not a git repository")
    _git(["add", "-A"], path)
    if _git(["status", "--porcelain"], path):
        _git(["commit", "-q", "-m", message or "Update agents"], path)
    remote = (git_status(path) or {}).get("remote")
    if not remote:
        return "Committed locally (this pack has no remote to push to)."
    try:
        _git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], path, 15)
        has_upstream = True
    except PackError:
        has_upstream = False
    if has_upstream:
        _git(["pull", "--rebase", "--quiet"], path, 300)
        _git(["push", "--quiet"], path, 300)
    else:  # first push of this branch
        _git(["push", "--quiet", "-u", "origin", "HEAD"], path, 300)
    return f"Committed and pushed to {remote}"


PACK_README = """# {title}

A pack of agents and tools for [Keel](https://github.com/EIM-Open-Source/keel).

{description}

## Install

```bash
keel pack add <this repo's git URL>
```

or, in the Keel dashboard: Packs → Add pack. Your git login is used, so a private
repository works for anyone who can clone it.

## Layout

- `agent-pack.yaml` — the pack's name, title, version and license
- `skills/<agent-name>/SKILL.md` — one folder per agent (same format as the built-in agents)
- `skills/<agent-name>/stages/NN-<stage>.md` — the agent's stages
- `tools/<tool-name>/TOOL.md` (+ code) — one folder per tool (same format as Keel's built-in tools)

Agent and tool names must be unique across every pack you install, so prefix them (e.g. `{prefix}-...`).
"""


def new_pack(path: Path, name: str, title: str = "", description: str = "", author: str = "",
             license: str = "Proprietary", git_init: bool = True) -> Path:
    """Scaffold an empty pack repository at ``path``."""
    if not NAME_RE.match(name or ""):
        raise PackError("Pack name must be lowercase words with hyphens, e.g. acme-agents")
    path = Path(path).expanduser()
    if path.exists() and any(path.iterdir()):
        raise PackError(f"{path} already exists and is not empty")
    (path / "skills").mkdir(parents=True, exist_ok=True)
    (path / "skills" / ".gitkeep").write_text("")
    (path / "tools").mkdir(exist_ok=True)
    (path / "tools" / ".gitkeep").write_text("")
    manifest = {"name": name, "title": title or name.replace("-", " ").title(), "description": description,
                "version": "0.1.0", "author": author, "license": license}
    (path / PACK_FILE).write_text(yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True), encoding="utf-8")
    (path / "README.md").write_text(PACK_README.format(title=manifest["title"], description=description,
                                                       prefix=name.split("-")[0]), encoding="utf-8")
    (path / ".gitignore").write_text(".DS_Store\n__pycache__/\n")
    if git_init:
        _git(["init", "-q"], path)
        try:
            _git(["symbolic-ref", "HEAD", "refs/heads/main"], path)
            _git(["add", "-A"], path)
            _git(["commit", "-q", "-m", "Create agent pack"], path)
        except PackError:
            pass  # no git identity configured yet: the first sync will commit
    return path
