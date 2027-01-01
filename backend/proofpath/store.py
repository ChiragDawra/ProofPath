"""All SQL lives here. Transactions are short and never wait on GitHub or a model."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import astuple, fields
from datetime import date

from psycopg import Connection
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.sql import SQL, Identifier, Placeholder
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .contracts import Plan, Skill
from .errors import AppError
from .evidence import EvidenceRow, Requirement

KEEP_DAYS = 30
BUSY_MINUTES = 5
ROWS_PER_INSERT = 500
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
EVIDENCE_COLUMNS = [f.name for f in fields(EvidenceRow)]


def make_pool(url: str) -> ConnectionPool:
    settings = conninfo_to_dict(url)
    host = str(settings.get("host") or "localhost")
    local = host in LOCAL_HOSTS or host.startswith("/")
    # Without this, a failed encrypted connection is silently retried in plain text.
    encrypt = {} if local or "sslmode" in settings else {"sslmode": "require"}
    return ConnectionPool(
        url,
        min_size=0,
        max_size=5,
        timeout=10,
        open=False,
        check=ConnectionPool.check_connection,
        # Supabase's transaction pooler cannot keep prepared statements.
        kwargs={"row_factory": dict_row, "prepare_threshold": None, **encrypt},
    )


class Store:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    @contextmanager
    def tx(self) -> Iterator["Tx"]:
        self.pool.open()  # does nothing if already open
        with self.pool.connection() as conn:
            yield Tx(conn)


class Tx:
    """One transaction. Commits on success and rolls back on any error."""

    def __init__(self, conn: Connection):
        self.conn = conn

    def _one(self, sql: str, *args) -> dict | None:
        return self.conn.execute(sql, args).fetchone()

    def _all(self, sql: str, *args) -> list[dict]:
        return self.conn.execute(sql, args).fetchall()

    def _insert(self, table: str, columns: Sequence[str], rows: list[tuple]) -> None:
        """Insert many rows with one statement.

        Not `executemany`: it uses pipelining, which Supabase's transaction pooler does not support.
        """
        row = SQL("({})").format(SQL(", ").join([Placeholder()] * len(columns)))
        for start in range(0, len(rows), ROWS_PER_INSERT):
            batch = rows[start : start + ROWS_PER_INSERT]
            self.conn.execute(
                SQL("insert into {} ({}) values {}").format(
                    Identifier(table),
                    SQL(", ").join(map(Identifier, columns)),
                    SQL(", ").join([row] * len(batch)),
                ),
                [value for values in batch for value in values],
            )

    # --- Journeys ---------------------------------------------------------------------------

    def delete_expired(self) -> None:
        self.conn.execute(
            "delete from journeys where created_at < now() - make_interval(days => %s)",
            (KEEP_DAYS,),
        )

    def insert_journey(
        self,
        *,
        token_hash: str,
        github_username: str,
        role: str,
        role_title: str,
        hours_per_week: int,
        deadline: date,
        resume_text: str,
    ) -> str:
        row = self._one(
            "insert into journeys (token_hash, github_username, role, role_title, hours_per_week,"
            " deadline, resume_text) values (%s, %s, %s, %s, %s, %s, %s) returning id",
            token_hash,
            github_username,
            role,
            role_title,
            hours_per_week,
            deadline,
            resume_text,
        )
        assert row
        return str(row["id"])

    def journey_by_token(self, token_hash: str) -> str | None:
        row = self._one(
            "select id from journeys where token_hash = %s"
            " and created_at > now() - make_interval(days => %s)",
            token_hash,
            KEEP_DAYS,
        )
        return str(row["id"]) if row else None

    def journey(self, jid: str) -> dict:
        row = self._one("select * from journeys where id = %s", jid)
        if not row:
            raise AppError(404, "journey_not_found", "That journey no longer exists.")
        return row

    def delete_journey(self, jid: str) -> None:
        self.conn.execute("delete from journeys where id = %s", (jid,))

    def advance_stage(self, jid: str, stage: str) -> None:
        """Move forward only, so that running an early step again does not hide later screens."""
        self.conn.execute(
            "update journeys set stage = %(s)s where id = %(j)s and"
            " array_position(array['created','profiled','scored','planned'], stage)"
            " < array_position(array['created','profiled','scored','planned'], %(s)s)",
            {"s": stage, "j": jid},
        )

    def take_lock(self, jid: str) -> bool:
        return bool(
            self._one(
                "update journeys set busy_until = now() + make_interval(mins => %s)"
                " where id = %s and (busy_until is null or busy_until < now()) returning id",
                BUSY_MINUTES,
                jid,
            )
        )

    def release_lock(self, jid: str) -> None:
        self.conn.execute("update journeys set busy_until = null where id = %s", (jid,))

    # --- Requirements, evidence and skills --------------------------------------------------

    def insert_requirements(self, jid: str, requirements: list[Requirement]) -> None:
        self._insert(
            "requirements",
            ("journey_id", "skill_id", "name", "level", "mentions", "weight"),
            [(jid, *astuple(r)) for r in requirements],
        )

    def requirements(self, jid: str) -> list[Requirement]:
        return [
            Requirement(r["skill_id"], r["name"], r["level"], r["mentions"], float(r["weight"]))
            for r in self._all(
                "select * from requirements where journey_id = %s order by weight desc, name", jid
            )
        ]

    def evidence(self, jid: str) -> list[EvidenceRow]:
        return [
            EvidenceRow(**{c: r[c] for c in EVIDENCE_COLUMNS})
            for r in self._all("select * from evidence where journey_id = %s order by id", jid)
        ]

    def save_skills(self, jid: str, skills: list[Skill], rows: list[EvidenceRow]) -> None:
        """Replace the skill map. The database checks the Proven rule when this commits."""
        kept = {s.id for s in skills}
        self.conn.execute("delete from skills where journey_id = %s", (jid,))  # and its evidence
        self._insert(
            "skills",
            ("journey_id", "skill_id", "name", "status", "confidence"),
            [(jid, s.id, s.name, s.status, s.confidence) for s in skills],
        )
        self._insert(
            "evidence",
            ("journey_id", *EVIDENCE_COLUMNS),
            [(jid, *astuple(r)) for r in rows if r.skill_id in kept],
        )

    # --- Struggles --------------------------------------------------------------------------

    def struggles(self, jid: str) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for r in self._all(
            "select skill_id, concept from struggles where journey_id = %s and cleared_at is null"
            " order by added_at, concept",
            jid,
        ):
            found.setdefault(r["skill_id"], []).append(r["concept"])
        return found

    def add_struggle(self, jid: str, skill_id: str, concept: str) -> None:
        self.conn.execute(
            "insert into struggles (journey_id, skill_id, concept) values (%s, %s, %s)"
            " on conflict (journey_id, skill_id, concept)"
            " do update set added_at = now(), cleared_at = null",
            (jid, skill_id, concept),
        )

    def clear_struggle(self, jid: str, skill_id: str, concept: str) -> None:
        self.conn.execute(
            "update struggles set cleared_at = now()"
            " where journey_id = %s and skill_id = %s and concept = %s",
            (jid, skill_id, concept),
        )

    # --- Plans ------------------------------------------------------------------------------

    def plan(self, jid: str) -> Plan | None:
        row = self._one(
            "select plan from plans where journey_id = %s order by version desc limit 1", jid
        )
        return Plan.model_validate(row["plan"]) if row else None

    def save_plan(self, jid: str, plan: Plan) -> None:
        self.conn.execute(
            "insert into plans (journey_id, version, plan) values (%s, %s, %s)"
            " on conflict (journey_id, version) do update set plan = excluded.plan",
            (jid, plan.version, Jsonb(plan.model_dump(mode="json"))),
        )

    # --- Quizzes ----------------------------------------------------------------------------

    def insert_quiz(
        self, jid: str, quiz_id: str, objective_id: str, skill_id: str, questions: list[dict]
    ) -> None:
        self.conn.execute(
            "insert into quizzes (id, journey_id, objective_id, skill_id, questions)"
            " values (%s, %s, %s, %s, %s)",
            (quiz_id, jid, objective_id, skill_id, Jsonb(questions)),
        )

    def quiz(self, jid: str, quiz_id: str) -> dict | None:
        return self._one(
            "select q.*, a.quiz_id is not null as graded from quizzes q"
            " left join quiz_attempts a on a.quiz_id = q.id"
            " where q.id = %s and q.journey_id = %s",
            quiz_id,
            jid,
        )

    def asked_prompts(self, jid: str, skill_id: str) -> list[str]:
        return [
            q["prompt"]
            for r in self._all(
                "select questions from quizzes where journey_id = %s and skill_id = %s"
                " order by created_at",
                jid,
                skill_id,
            )
            for q in r["questions"]
        ]

    def insert_attempt(
        self, jid: str, quiz_id: str, answers: list[dict], result: dict, score: int, total: int
    ) -> None:
        self.conn.execute(
            "insert into quiz_attempts (quiz_id, journey_id, answers, result, score, total)"
            " values (%s, %s, %s, %s, %s, %s)",
            (quiz_id, jid, Jsonb(answers), Jsonb(result), score, total),
        )

    # --- Scans and events -------------------------------------------------------------------

    def insert_scan(
        self, jid: str, kind: str, repos: dict, checked: int, changed: int, readiness: int
    ) -> None:
        self.conn.execute(
            "insert into scans (journey_id, kind, repos, repos_checked, repos_changed, readiness)"
            " values (%s, %s, %s, %s, %s, %s)",
            (jid, kind, Jsonb(repos), checked, changed, readiness),
        )
        self.conn.execute("update journeys set last_scanned_at = now() where id = %s", (jid,))

    def last_scan(self, jid: str) -> dict | None:
        return self._one("select * from scans where journey_id = %s order by id desc limit 1", jid)

    def readiness_history(self, jid: str) -> list[dict]:
        return self._all(
            "select created_at, readiness from scans where journey_id = %s order by id", jid
        )

    def add_event(self, jid: str, kind: str, **data: object) -> None:
        self.conn.execute(
            "insert into events (journey_id, type, data) values (%s, %s, %s)",
            (jid, kind, Jsonb(data)),
        )

    # --- Limits -----------------------------------------------------------------------------

    def count_model_call(self, jid: str | None, daily: int, per_journey: int) -> None:
        """Count one call, or refuse it. Counting and checking are one statement, so two requests
        at once cannot both take the last call."""
        today = self._one(
            "insert into model_usage as u (day, calls) values (current_date, 1)"
            " on conflict (day) do update set calls = u.calls + 1 where u.calls < %s"
            " returning calls",
            daily,
        )
        if not today:
            raise AppError(
                429,
                "daily_limit_reached",
                "The AI limit for today is used up. It resets tomorrow.",
            )
        if jid and not self._one(
            "update journeys set model_calls = model_calls + 1"
            " where id = %s and model_calls < %s returning id",
            jid,
            per_journey,
        ):
            raise AppError(429, "journey_limit_reached", "This journey has used all its AI calls.")
