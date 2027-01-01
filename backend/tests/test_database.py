"""The database must refuse a Proven skill without proof, even if our own code has a bug."""

import psycopg
import pytest

from proofpath.errors import AppError
from proofpath.store import Store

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
