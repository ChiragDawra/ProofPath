"""The database must refuse a Proven skill without proof, even if our own code has a bug."""

from datetime import UTC, datetime

import psycopg
import pytest
from pydantic import ValidationError

from proofpath.config import Settings
from proofpath.contracts import Skill
from proofpath.errors import AppError
from proofpath.evidence import EvidenceRow, Requirement
from proofpath.store import ROWS_PER_INSERT, Store, make_pool

URL = "https://github.com/me/app/blob/" + "a" * 40 + "/Dockerfile#L1"


@pytest.fixture
def jid(pool):
    with pool.connection() as conn:
        conn.execute("truncate journeys, model_usage cascade")
        return conn.execute(
            "insert into journeys (token_hash, github_username, role, role_title, hours_per_week,"
            " deadline, resume_text) values ('h', 'me', 'sde', 'x', 5, '2027-06-01', 'r')"
            " returning id"
        ).fetchone()["id"]


def add_skill(conn, jid, status):
    conn.execute(
        "insert into skills (journey_id, skill_id, name, status, confidence)"
        " values (%s, 'docker', 'Docker', %s, 0.7)",
        (jid, status),
    )


def add_evidence(conn, jid, accepted=True, url=URL):
    conn.execute(
        "insert into evidence (journey_id, id, skill_id, kind, source, repo, path, label, url,"
        " quote, accepted, rejected_reason)"
        " values (%s, 'ev_1', 'docker', 'repo_file', 'rule', 'app', 'Dockerfile', 'x', %s, 'FROM',"
        " %s, %s)",
        (jid, url, accepted, None if accepted else "no"),
    )


def test_proven_with_accepted_evidence_is_saved(pool, jid):
    with pool.connection() as conn:
        add_skill(conn, jid, "proven")
        add_evidence(conn, jid)


@pytest.mark.parametrize("accepted", [None, False])
def test_proven_without_accepted_evidence_is_refused(pool, jid, accepted):
    with pytest.raises(psycopg.errors.CheckViolation), pool.connection() as conn:
        add_skill(conn, jid, "proven")
        if accepted is not None:
            add_evidence(conn, jid, accepted=accepted)


@pytest.mark.parametrize(
    "change",
    ["delete from evidence", "update evidence set accepted = false, rejected_reason = 'x'"],
)
def test_taking_evidence_away_from_a_proven_skill_is_refused(pool, jid, change):
    with pool.connection() as conn:
        add_skill(conn, jid, "proven")
        add_evidence(conn, jid)
    with pytest.raises(psycopg.errors.CheckViolation), pool.connection() as conn:
        conn.execute(change)


def test_status_cannot_be_changed_to_proven_by_hand(pool, jid):
    with pool.connection() as conn:
        add_skill(conn, jid, "claimed")
    with pytest.raises(psycopg.errors.CheckViolation), pool.connection() as conn:
        conn.execute("update skills set status = 'proven'")


@pytest.mark.parametrize(
    "url",
    ["https://github.com/me/app/blob/main/Dockerfile", "https://evil.example/a", None],
)
def test_repo_evidence_needs_a_link_to_a_fixed_commit(pool, jid, url):
    with pytest.raises(psycopg.errors.CheckViolation), pool.connection() as conn:
        add_skill(conn, jid, "claimed")
        add_evidence(conn, jid, url=url)


def test_every_table_blocks_the_public_api(pool):
    with pool.connection() as conn:
        rows = conn.execute(
            "select relname, relrowsecurity from pg_class"
            " where relnamespace = 'public'::regnamespace and relkind = 'r'"
        ).fetchall()
        policies = conn.execute("select count(*) as n from pg_policies").fetchone()["n"]
    assert len(rows) == 11
    assert all(r["relrowsecurity"] for r in rows)
    assert policies == 0


def test_lock_is_exclusive_and_expires(pool, jid):
    with Store(pool).tx() as tx:
        assert tx.take_lock(jid)
        assert not tx.take_lock(jid)
        tx.conn.execute("update journeys set busy_until = now() - interval '1 second'")
        assert tx.take_lock(jid)


def test_model_call_limits(pool, jid):
    store = Store(pool)
    for _ in range(2):
        with store.tx() as tx:
            tx.count_model_call(jid, daily=5, per_journey=2)
    with pytest.raises(AppError) as error, store.tx() as tx:
        tx.count_model_call(jid, daily=5, per_journey=2)
    assert error.value.code == "journey_limit_reached"
    # The refused call must not use up the shared daily limit.
    with store.tx() as tx:
        assert tx.conn.execute("select calls from model_usage").fetchone()["calls"] == 2
    with pytest.raises(AppError) as error, store.tx() as tx:
        tx.count_model_call(None, daily=2, per_journey=99)
    assert error.value.code == "daily_limit_reached"


def test_expired_journeys_are_deleted_and_cannot_sign_in(pool, jid):
    with Store(pool).tx() as tx:
        assert tx.journey_by_token("h") == str(jid)
        tx.conn.execute("update journeys set created_at = now() - interval '31 days'")
        assert tx.journey_by_token("h") is None
        tx.delete_expired()
        assert tx.conn.execute("select count(*) as n from journeys").fetchone()["n"] == 0


def many_skills(count):
    skills = [
        Skill(id=f"s{i}", name=f"Skill {i}", status="claimed", confidence=0.3, in_target_role=True)
        for i in range(count)
    ]
    rows = [
        EvidenceRow(id=f"ev_{i}", skill_id=f"s{i}", kind="resume_line", label="Resume", quote="x")
        for i in range(count)
    ]
    # One row with every optional value set, next to rows where they are empty.
    rows[0] = EvidenceRow(
        id="ev_0",
        skill_id="s0",
        kind="repo_file",
        label="app: Dockerfile",
        quote="FROM",
        repo="app",
        path="Dockerfile",
        url=URL,
        authored_at=datetime(2026, 5, 1, tzinfo=UTC),
        usage_confirmed=True,
    )
    return skills, rows


def test_bulk_inserts_avoid_pipelining(pool, jid, monkeypatch):
    """Supabase's transaction pooler does not support pipelining, which `executemany` uses."""

    def refuse(*args, **kwargs):
        raise AssertionError("pipelining is not supported by the pooler")

    monkeypatch.setattr(psycopg.Connection, "_pipeline_nolock", refuse)
    monkeypatch.setattr(psycopg.Connection, "pipeline", refuse)
    needed = [
        Requirement("s0", "Skill 0", "required", 2, 1.5),
        Requirement("s1", "B", "preferred", 1, 1),
    ]
    with Store(pool).tx() as tx:
        tx.insert_requirements(jid, needed)
        tx.save_skills(jid, *many_skills(3))
        tx.insert_requirements(jid, [])
    with pool.connection() as conn:
        assert conn.execute("select count(*) n from requirements").fetchone()["n"] == 2
        assert conn.execute("select count(*) n from skills").fetchone()["n"] == 3
        found = conn.execute("select * from evidence order by id").fetchall()
    assert [(r["id"], r["repo"], r["usage_confirmed"]) for r in found] == [
        ("ev_0", "app", True),
        ("ev_1", None, False),
        ("ev_2", None, False),
    ]
    assert found[0]["authored_at"] == datetime(2026, 5, 1, tzinfo=UTC)


def test_large_inserts_are_split_without_losing_rows(pool, jid):
    count = ROWS_PER_INSERT * 2 + 1
    with Store(pool).tx() as tx:
        tx.save_skills(jid, *many_skills(count))
    with pool.connection() as conn:
        assert conn.execute("select count(distinct id) n from evidence").fetchone()["n"] == count


@pytest.mark.parametrize(
    ("url", "sslmode"),
    [
        ("postgresql://u:p@aws-0-eu.pooler.supabase.com:6543/postgres", "require"),
        ("postgresql://u:p@aws-0-eu.pooler.supabase.com:6543/postgres?sslmode=verify-full", None),
        ("postgresql://localhost:5432/proofpath", None),
        ("postgresql://postgres@/postgres?host=/tmp/pg", None),
    ],
)
def test_remote_databases_must_use_encryption(url, sslmode):
    assert make_pool(url).kwargs.get("sslmode") == sslmode


@pytest.mark.parametrize(
    ("url", "hint"),
    [
        ("https://secret-ref.supabase.co", "Transaction pooler"),
        ("postgresql://postgres.secret-ref:[YOUR-PASSWORD]@host:6543/postgres", "placeholder"),
        ("postgresql://postgres.secret-ref:[hunter2]@host:6543/postgres", "square brackets"),
    ],
)
def test_a_wrong_database_url_is_explained_without_repeating_it(url, hint):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url=url)
    assert hint in str(error.value)
    assert "secret-ref" not in str(error.value)
    assert "hunter2" not in str(error.value)
