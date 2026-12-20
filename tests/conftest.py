import os
from pathlib import Path

import pytest

from keel.config import Settings

REPO = Path(__file__).resolve().parents[1]
SKILLS = REPO / "skills"

# Store tests also run against Postgres when this is set, e.g.
# KEEL_TEST_PG_URL=postgresql+psycopg://agents:agents@localhost:5432/keel
PG_URL = os.environ.get("KEEL_TEST_PG_URL")


@pytest.fixture(autouse=True)
def _private_logs(tmp_path, monkeypatch):
    """Code that builds its own Settings() (the CLI, servers) must not write logs into the repo."""
    monkeypatch.setenv("KEEL_LOGS_DIR", str(tmp_path / "logs"))


@pytest.fixture(autouse=True)
def _no_extensions(monkeypatch):
    """Installed extensions (e.g. a private app package in the same venv) must not change test results."""
    from keel import extensions

    monkeypatch.setenv("KEEL_EXTENSIONS", "off")
    extensions._loaded = None
    yield
    extensions._loaded = None


@pytest.fixture
def settings(tmp_path):
    """Settings with an empty SQLite database in a temp folder (never the real data/)."""
    return Settings(
        skills_dir=SKILLS,
        runs_dir=tmp_path / "runs",
        context_dir=tmp_path / "ctx",
        packs_dir=tmp_path / "packs",
        tools_dir=REPO / "tools",
        files_dir=tmp_path / "files",
        logs_dir=tmp_path / "logs",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
    )


def _reset_pg(url: str) -> None:
    from keel.store import Store, metadata

    store = Store(url)
    metadata.drop_all(store.engine)
    metadata.create_all(store.engine)


@pytest.fixture(params=["sqlite"] + (["postgres"] if PG_URL else []))
def store_settings(request, settings):
    """Like ``settings`` but parametrized over every available database backend."""
    if request.param == "postgres":
        _reset_pg(PG_URL)
        settings.database_url = PG_URL
    return settings
