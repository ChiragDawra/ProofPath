import os
import shutil
import subprocess
import tempfile
from datetime import date, timedelta
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

# The app reads .env when it is imported. Tests must never see a developer's real database or keys.
os.environ["DATABASE_URL"] = "postgresql://localhost:1/not-used-by-tests"
os.environ["GITHUB_TOKEN"] = os.environ["GEMINI_API_KEY"] = os.environ["GROQ_API_KEY"] = ""

from proofpath.catalog import get_catalog
from proofpath.config import Settings
from proofpath.github import GitHub
from proofpath.llm import LLM
from proofpath.main import app
from proofpath.scanner import Scanner
from proofpath.service import Service, get_service
from proofpath.store import Store, make_pool

from .fakes import FakeGitHub, FakeModel

MIGRATIONS = sorted((Path(__file__).parents[2] / "supabase" / "migrations").glob("*.sql"))
TODAY = date(2027, 1, 4)


@pytest.fixture(scope="session")
def database_url():
    """A throwaway local Postgres, or TEST_DATABASE_URL if set. That database gets wiped, so its
    name must contain 'test'."""
    if url := os.environ.get("TEST_DATABASE_URL"):
        name = psycopg.conninfo.conninfo_to_dict(url).get("dbname") or ""
        if "test" not in str(name):
            pytest.exit("TEST_DATABASE_URL gets wiped, so its database name must contain 'test'")
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("drop schema public cascade; create schema public")
        _migrate(url)
        yield url
        return
    if not shutil.which("initdb"):
        pytest.skip("needs TEST_DATABASE_URL or a local Postgres install")
    # A short path: Unix socket paths have a length limit.
    folder = tempfile.mkdtemp(prefix="pp", dir="/tmp")
    cluster = f"{folder}/data"
    env = {**os.environ, "LC_ALL": "C"}
    try:
        subprocess.run(
            ["initdb", "-D", cluster, "-U", "postgres", "-A", "trust", "-E", "UTF8", "--no-sync"],
            check=True,
            capture_output=True,
            env=env,
        )
        options = f"-c listen_addresses='' -c unix_socket_directories={folder} -c fsync=off"
        # Output goes to a file: the server would hold a captured pipe open and block here.
        with open(f"{folder}/pg_ctl.log", "w") as log:
            subprocess.run(
                ["pg_ctl", "-D", cluster, "-o", options, "-l", f"{folder}/log", "-w", "start"],
                check=True,
                stdout=log,
                stderr=log,
                env=env,
            )
        url = f"postgresql://postgres@/postgres?host={folder}"
        _migrate(url)
        yield url
    finally:
        subprocess.run(
            ["pg_ctl", "-D", cluster, "-m", "immediate", "stop"], capture_output=True, env=env
        )
        shutil.rmtree(folder)


def _migrate(url: str) -> None:
    with psycopg.connect(url) as conn:
        for path in MIGRATIONS:
            conn.execute(path.read_text())


@pytest.fixture(scope="session")
def pool(database_url):
    pool = make_pool(database_url)
    pool.open()
    yield pool
    pool.close()


@pytest.fixture
def github():
    return FakeGitHub()


@pytest.fixture
def model():
    return FakeModel()


@pytest.fixture
def scan(github):
    """Scan the fake account and return evidence by skill id."""

    def run(recheck=None):
        client = GitHub("token", transport=github.transport())
        login, user_id = client.user("octo-dev")
        scans = Scanner(client, get_catalog()).scan(client.repos(login), login, user_id, recheck)
        found = {}
        for s in scans:
            for e in s.evidence:
                found.setdefault(e.skill_id, []).append(e)
        return found

    return run


@pytest.fixture
def service(pool, github, model):
    with pool.connection() as conn:
        conn.execute("truncate journeys, model_usage cascade")
    return Service(
        Settings(_env_file=None),
        Store(pool),
        GitHub("token", transport=github.transport()),
        LLM([model]),
        get_catalog(),
        today=lambda: TODAY,
    )


@pytest.fixture
def api(service):
    app.dependency_overrides[get_service] = lambda: service
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def start(api):
    """Create a journey and sign the client in."""

    def run(**changes):
        form = {
            "github_username": "octo-dev",
            "hours_per_week": 10,
            "deadline": (TODAY + timedelta(days=70)).isoformat(),
            "role": "cloud_devops",
            "resume_text": "Skills: Docker, Kubernetes, AWS, Python",
        } | changes
        r = api.post("/journeys", data=form)
        if r.status_code == 201:
            api.headers["Authorization"] = f"Bearer {r.json()['session_token']}"
        return r

    return run
