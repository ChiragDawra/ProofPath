"""What each route does. Agents propose, this code checks and saves."""

import hashlib
import logging
import secrets
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache

from . import contracts as c
from .agents.guide import answer_question
from .agents.job_reader import read_job
from .agents.planner import personalize
from .agents.profiler import deep_search
from .agents.quizmaster import grade_code, write_quiz
from .catalog import Catalog, get_catalog
from .config import Settings, get_settings
from .documents import parse_job, parse_resume, read_resume_pdf
from .errors import AppError, ModelUnavailable, model_needed
from .evidence import EvidenceRow, clean_quote, derive_skills, evidence_id
from .github import GitHub, Repo, github_unavailable
from .llm import LLM, Guard, build_llm
from .scanner import RepoScan, Scanner
from .scheduler import (
    add_review,
    apply_statuses,
    build_plan,
    find_objective,
    redraft,
)
from .scoring import score
from .store import Store, Tx, make_pool

log = logging.getLogger(__name__)

MAX_RESUME_BYTES = 4 * 1024 * 1024
MAX_RESUME_CHARS = 40_000
MIN_JOB_CHARS = 30
MAX_DEADLINE_DAYS = 365


class Service:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        github: GitHub,
        llm: LLM,
        catalog: Catalog,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ):
        self.settings = settings
        self.store = store
        self.github = github
        self.llm = llm
        self.catalog = catalog
        self.scanner = Scanner(github, catalog)
        self.today = today

    # --- Helpers ----------------------------------------------------------------------------

    def _guard(self, jid: str | None) -> Guard:
        def count() -> None:
            with self.store.tx() as tx:
                tx.count_model_call(
                    jid,
                    self.settings.daily_model_call_limit,
                    self.settings.session_model_call_limit,
                )

        return count

    @contextmanager
    def _locked(self, jid: str) -> Iterator[None]:
        with self.store.tx() as tx:
            if not tx.take_lock(jid):
                raise AppError(
                    409,
                    "already_running",
                    "Another step is still running. Wait for it to finish.",
                    retryable=True,
                )
        try:
            yield
        finally:
            with self.store.tx() as tx:
                tx.release_lock(jid)

    def _skills(self, tx: Tx, jid: str, rows: list[EvidenceRow] | None = None) -> list[c.Skill]:
        requirements = tx.requirements(jid)
        names = {s.id: s.name for s in self.catalog.skills.values()}
        names |= {r.skill_id: r.name for r in requirements}
        return derive_skills(
            tx.evidence(jid) if rows is None else rows, requirements, names, tx.struggles(jid)
        )

    def _gaps(self, tx: Tx, jid: str, skills: list[c.Skill]) -> c.GapResult:
        return score(tx.requirements(jid), skills)

    def _journey(self, tx: Tx, jid: str) -> c.Journey:
        row = tx.journey(jid)
        skills = self._skills(tx, jid)
        return c.Journey(
            github_username=row["github_username"],
            role=row["role"],
            role_title=row["role_title"],
            hours_per_week=row["hours_per_week"],
            deadline=row["deadline"],
            stage=row["stage"],
            created_at=row["created_at"],
            last_scanned_at=row["last_scanned_at"],
            skills=skills,
            gaps=self._gaps(tx, jid, skills) if row["stage"] in ("scored", "planned") else None,
            plan=tx.plan(jid),
        )

    def _update_plan(self, tx: Tx, jid: str, skills: list[c.Skill]) -> list[str]:
        """Match the plan to the skill map. Returns objectives that were just completed."""
        plan = tx.plan(jid)
        if not plan:
            return []
        before = plan.model_dump()
        done = apply_statuses(plan, {s.id for s in skills if s.status == "proven"}, self.catalog)
        if plan.model_dump() != before:
            plan.version += 1
            tx.save_plan(jid, plan)
        return done

    # --- Journey ----------------------------------------------------------------------------

    def authenticate(self, token: str) -> str:
        if token:
            with self.store.tx() as tx:
                if jid := tx.journey_by_token(_hash(token)):
                    return jid
        raise AppError(401, "not_signed_in", "Your session has ended. Start a new journey.")

    def create_journey(
        self,
        *,
        github_username: str,
        hours_per_week: int,
        deadline: date,
        role: c.Role,
        job_description: str,
        resume_text: str,
        resume_pdf: bytes | None,
    ) -> c.JourneyCreated:
        today = self.today()
        if deadline <= today:
            raise AppError(422, "deadline_invalid", "Pick a deadline in the future.")
        if deadline > today + timedelta(days=MAX_DEADLINE_DAYS):
            raise AppError(422, "deadline_invalid", "Pick a deadline within one year.")

        job = job_description.replace("\x00", "").strip()
        if job:
            role = "custom"
            if len(job) < MIN_JOB_CHARS:
                raise AppError(422, "job_too_short", "Paste the full job description.")
        elif role == "custom":
            raise AppError(422, "job_missing", "Paste a job description or pick a role.")

        if resume_pdf:
            if len(resume_pdf) > MAX_RESUME_BYTES:
                raise AppError(413, "resume_too_large", "Your resume must be 4 MB or smaller.")
            resume = read_resume_pdf(resume_pdf)[:MAX_RESUME_CHARS]
        else:
            resume = resume_text.replace("\x00", "").strip()
        if not resume:
            raise AppError(422, "resume_missing", "Upload your resume or paste its text.")

        login, _ = self.github.user(github_username.strip().lstrip("@"))

        warnings: list[str] = []
        if job:
            title, suggested = None, []
            try:
                title, suggested = read_job(self.llm, self._guard(None), job)
            except (ModelUnavailable, AppError):
                warnings.append(
                    "We read the job description without AI, so less common skills may be missing."
                )
            requirements, jd_rows = parse_job(job, self.catalog, suggested)
            role_title = title or "Custom role"
        else:
            preset = self.catalog.roles[role]
            requirements, jd_rows = parse_job(preset.description, self.catalog)
            role_title = preset.title
        if not requirements:
            raise AppError(
                422, "job_no_skills", "We found no technical skills in that job description."
            )

        rows = jd_rows + parse_resume(resume, self.catalog, requirements)
        token = secrets.token_urlsafe(32)
        with self.store.tx() as tx:
            tx.delete_expired()
            jid = tx.insert_journey(
                token_hash=_hash(token),
                github_username=login,
                role=role,
                role_title=role_title,
                hours_per_week=hours_per_week,
                deadline=deadline,
                resume_text=resume,
            )
            tx.insert_requirements(jid, requirements)
            tx.save_skills(jid, self._skills(tx, jid, rows), rows)
            tx.add_event(jid, "journey_created")
            journey = self._journey(tx, jid)
        return c.JourneyCreated(session_token=token, journey=journey, warnings=warnings)

    def get_journey(self, jid: str) -> c.Journey:
        with self.store.tx() as tx:
            return self._journey(tx, jid)

    def delete_journey(self, jid: str) -> None:
        with self.store.tx() as tx:
            tx.delete_journey(jid)

    # --- Profile ----------------------------------------------------------------------------

    def profile(self, jid: str) -> c.ProfileResult:
        with self._locked(jid):
            with self.store.tx() as tx:
                journey = tx.journey(jid)
                old = tx.evidence(jid)
            login, user_id = self.github.user(journey["github_username"])
            repos = self.github.repos(login)
            scans = self.scanner.scan(repos, login, user_id, _accepted(old))
            if repos and all(s.failed for s in scans):
                raise github_unavailable("GitHub did not let us read any repo.")
            rows = _merge(old, scans, {r.name for r in repos})

            with self.store.tx() as tx:
                skills = self._skills(tx, jid, rows)
            unproven = [s for s in skills if s.in_target_role and s.status != "proven"]
            deep = "not_needed"
            if unproven and any(s.files for s in scans):
                deep = "skipped"
                try:
                    rows += deep_search(
                        self.llm, self._guard(jid), self.scanner, scans, unproven, login, user_id
                    )
                    deep = "done"
                except (ModelUnavailable, AppError) as exc:
                    log.info("deep search skipped: %s", type(exc).__name__)

            with self.store.tx() as tx:
                skills = self._skills(tx, jid, rows)
                tx.save_skills(jid, skills, rows)
                self._update_plan(tx, jid, skills)
                readiness = self._gaps(tx, jid, skills).readiness
                read = [s for s in scans if not s.failed]
                tx.insert_scan(
                    jid, "full", _snapshot([s.repo for s in read]), len(read), len(read), readiness
                )
                tx.advance_stage(jid, "profiled")
                tx.add_event(jid, "profiled", repos=len(read), deep_search=deep)
        return c.ProfileResult(
            skills=skills,
            repos_checked=len(read),
            deep_search=deep,
            warnings=_warnings(repos, scans),
        )

    def rescan(self, jid: str) -> c.RescanResult:
        with self._locked(jid):
            with self.store.tx() as tx:
                journey = tx.journey(jid)
                last = tx.last_scan(jid)
                old = tx.evidence(jid)
                before = self._skills(tx, jid)
            if not last:
                raise _not_ready("Build your skill map first.")
            login, user_id = self.github.user(journey["github_username"])
            repos = self.github.repos(login)
            seen = last["repos"]
            changed = [
                r for r in repos if r.name not in seen or seen[r.name]["pushed_at"] != r.pushed_at
            ]
            scans = self.scanner.scan(changed, login, user_id, _accepted(old))
            failed = {s.repo.name for s in scans if s.failed}
            if changed and len(failed) == len(changed):
                raise github_unavailable("GitHub did not let us read your changed repos.")
            rows = _merge(old, scans, {r.name for r in repos})

            with self.store.tx() as tx:
                after = self._skills(tx, jid, rows)
                tx.save_skills(jid, after, rows)
                completed = self._update_plan(tx, jid, after)
                ready_before = self._gaps(tx, jid, before).readiness
                ready_after = self._gaps(tx, jid, after).readiness
                # A repo we could not read keeps its old entry, so the next re-scan tries again.
                snapshot = _snapshot([r for r in repos if r.name not in failed])
                snapshot |= {name: seen[name] for name in failed if name in seen}
                checked = len(changed) - len(failed)
                tx.insert_scan(jid, "rescan", snapshot, len(repos), checked, ready_after)
                flips, regressions = _compare(before, after)
                tx.add_event(
                    jid,
                    "rescanned",
                    proven=[f.skill_id for f in flips],
                    lost=[f.skill_id for f in regressions],
                )
        return c.RescanResult(
            repos_checked=len(repos),
            repos_changed=checked,
            readiness_before=ready_before,
            readiness_after=ready_after,
            flips=flips,
            regressions=regressions,
            objectives_completed=completed,
            warnings=_warnings(repos, scans),
        )

    # --- Gaps and plan ----------------------------------------------------------------------

    def gaps(self, jid: str) -> c.GapResult:
        with self.store.tx() as tx:
            if tx.journey(jid)["stage"] == "created":
                raise _not_ready("Build your skill map first.")
            result = self._gaps(tx, jid, self._skills(tx, jid))
            tx.advance_stage(jid, "scored")
            return result

    def plan(self, jid: str) -> c.Plan:
        with self._locked(jid):
            with self.store.tx() as tx:
                journey = tx.journey(jid)
                if journey["stage"] not in ("scored", "planned"):
                    raise _not_ready("Score your readiness first.")
                gaps = self._gaps(tx, jid, self._skills(tx, jid)).gaps
                old = tx.plan(jid)
                last = tx.last_scan(jid)
            start, deadline = self.today(), journey["deadline"]
            if deadline <= start:
                raise AppError(
                    409, "deadline_passed", "Your deadline has passed. Start a new journey."
                )
            hours = journey["hours_per_week"]
            repos = last["repos"] if last else {}
            drafts = redraft(old, gaps, hours, self.catalog)
            newest = max(repos, key=lambda name: repos[name]["pushed_at"], default=None)
            for o in drafts:
                skill = self.catalog.skills.get(o.skill_id)
                # Configuration files suit any repo. A new library or language may not.
                fits_any = skill and skill.files and not skill.imports
                if o.build_task and o.status != "done" and fits_any:
                    o.build_task.repo = newest
            plan = build_plan(
                drafts, start, deadline, hours, old.version + 1 if old else 1, self.catalog
            )
            try:
                personalize(self.llm, self._guard(jid), plan, journey["role_title"], repos)
            except (ModelUnavailable, AppError) as exc:
                log.info("plan uses template text: %s", type(exc).__name__)
            with self.store.tx() as tx:
                tx.save_plan(jid, plan)
                tx.advance_stage(jid, "planned")
                tx.add_event(jid, "planned", version=plan.version)
        return plan

    # --- Quiz -------------------------------------------------------------------------------

    def create_quiz(self, jid: str, objective_id: str) -> c.Quiz:
        with self._locked(jid):
            with self.store.tx() as tx:
                plan = tx.plan(jid)
                objective = find_objective(plan, objective_id) if plan else None
                if not plan or not objective:
                    raise AppError(
                        404, "objective_not_found", "That objective is not in your plan."
                    )
                asked = tx.asked_prompts(jid, objective.skill_id)
            skill = self.catalog.skills.get(objective.skill_id)
            concepts = objective.concepts or (list(skill.concepts) if skill else [objective.skill])
            try:
                questions = write_quiz(self.llm, self._guard(jid), objective, concepts, asked)
            except ModelUnavailable as exc:
                raise model_needed("write a quiz") from exc
            quiz_id = "qz_" + secrets.token_hex(8)
            with self.store.tx() as tx:
                tx.insert_quiz(jid, quiz_id, objective.id, objective.skill_id, questions)
                if objective.status == "todo":
                    objective.status = "in_progress"
                    tx.save_plan(jid, plan)
        return c.Quiz(
            id=quiz_id,
            objective_id=objective.id,
            skill_id=objective.skill_id,
            questions=[_public_question(q) for q in questions],
        )

    def grade_quiz(
        self, jid: str, quiz_id: str, answers: list[c.SubmittedAnswer]
    ) -> c.GradeResponse:
        with self._locked(jid):
            with self.store.tx() as tx:
                quiz = tx.quiz(jid, quiz_id)
            if not quiz:
                raise AppError(404, "quiz_not_found", "That quiz does not exist.")
            if quiz["graded"]:
                raise AppError(409, "quiz_already_graded", "This quiz is graded. Start a new one.")
            given = {a.question_id: a for a in answers}
            skill_id = quiz["skill_id"]
            graded, rows = [], []
            for q in quiz["questions"]:
                answer = given.get(q["id"])
                correct, explanation = self._grade_one(jid, q, answer)
                eid = evidence_id(skill_id, "quiz_answer", quiz_id, q["id"])
                graded.append(
                    c.GradedAnswer(
                        question_id=q["id"],
                        concept=q["concept"],
                        correct=correct,
                        correct_option=q.get("correct_option"),
                        explanation=explanation,
                        evidence_id=eid,
                    )
                )
                rows.append(
                    EvidenceRow(
                        id=eid,
                        skill_id=skill_id,
                        kind="quiz_answer",
                        label=f"Quiz: {q['concept']}",
                        quote=clean_quote(q["prompt"]),
                        accepted=correct,
                        rejected_reason=None if correct else "Answered incorrectly.",
                    )
                )
            with self.store.tx() as tx:
                return self._save_grades(tx, jid, quiz, answers, graded, rows)

    def _grade_one(
        self, jid: str, question: dict, answer: c.SubmittedAnswer | None
    ) -> tuple[bool, str]:
        if question["type"] == "mcq":
            chosen = answer.option if answer else None
            return chosen == question["correct_option"], question["explanation"]
        try:
            grade = grade_code(
                self.llm, self._guard(jid), question, (answer.code if answer else None) or ""
            )
        except ModelUnavailable as exc:
            raise model_needed("grade your code answer") from exc
        return grade.correct, grade.explanation

    def _save_grades(
        self,
        tx: Tx,
        jid: str,
        quiz: dict,
        answers: list[c.SubmittedAnswer],
        graded: list[c.GradedAnswer],
        rows: list[EvidenceRow],
    ) -> c.GradeResponse:
        skill_id = quiz["skill_id"]
        struggling = tx.struggles(jid).get(skill_id, [])
        wrong = list(dict.fromkeys(g.concept for g in graded if not g.correct))
        right = [x for x in dict.fromkeys(g.concept for g in graded) if x not in wrong]
        added = [x for x in wrong if x not in struggling]
        cleared = [x for x in right if x in struggling]
        for concept in wrong:
            tx.add_struggle(jid, skill_id, concept)
        for concept in cleared:
            tx.clear_struggle(jid, skill_id, concept)
        result = c.QuizResult(
            quiz_id=quiz["id"],
            score=sum(g.correct for g in graded),
            total=len(graded),
            answers=graded,
            struggling_added=added,
            struggling_cleared=cleared,
        )
        tx.insert_attempt(
            jid,
            quiz["id"],
            [a.model_dump() for a in answers],
            result.model_dump(),
            result.score,
            result.total,
        )
        all_rows = tx.evidence(jid) + rows
        tx.save_skills(jid, self._skills(tx, jid, all_rows), all_rows)

        plan = tx.plan(jid)
        assert plan  # a quiz can only be made from a plan
        before = plan.model_dump()
        changes = self._replan(plan, quiz["objective_id"], skill_id, wrong, tx.struggles(jid))
        if plan.model_dump() != before:
            plan.version += 1
            tx.save_plan(jid, plan)
        tx.add_event(jid, "quiz_graded", skill=skill_id, score=result.score, struggling=wrong)
        return c.GradeResponse(result=result, plan=plan, plan_changes=changes)

    def _replan(
        self,
        plan: c.Plan,
        objective_id: str,
        skill_id: str,
        wrong: list[str],
        struggles: dict[str, list[str]],
    ) -> list[str]:
        changes = []
        objective = find_objective(plan, objective_id)
        finished = objective and objective.kind == "learn" and objective.done_by == "quiz"
        if finished and not wrong and objective.status != "done":
            objective.status = "done"
            changes.append(f"You finished '{objective.goal}'.")
        still = struggles.get(skill_id, [])
        for week in plan.weeks:
            for o in week.objectives:
                if (
                    o.kind == "review"
                    and o.skill_id == skill_id
                    and o.status != "done"
                    and not set(o.concepts) & set(still)
                ):
                    o.status = "done"
                    changes.append(f"Your {o.skill} review is done.")
            week.hours = sum(o.hours for o in week.objectives if o.status != "done")
        if wrong and objective and objective.status != "done":
            skill = self.catalog.skills.get(skill_id)
            changes += add_review(plan, objective, wrong, skill.easier if skill else None)
        return changes

    # --- Chat and report --------------------------------------------------------------------

    def chat(self, jid: str, message: str) -> c.ChatAnswer:
        with self.store.tx() as tx:
            journey = self._journey(tx, jid)
            gaps = self._gaps(tx, jid, journey.skills)
        if journey.stage == "created":
            raise _not_ready("Build your skill map first.")
        try:
            return answer_question(self.llm, self._guard(jid), journey, gaps, message)
        except ModelUnavailable as exc:
            raise model_needed("answer that") from exc

    def report(self, jid: str) -> c.Report:
        with self.store.tx() as tx:
            journey = self._journey(tx, jid)
            gaps = self._gaps(tx, jid, journey.skills)
            last = tx.last_scan(jid)
            history = tx.readiness_history(jid)
        if not last:
            raise _not_ready("Build your skill map first.")
        objectives = [o for w in journey.plan.weeks for o in w.objectives] if journey.plan else []
        unfinished = [o for o in objectives if o.status != "done"]
        steps = [f"{o.goal} ({o.hours} h)" for o in unfinished[:3]]
        if any(o.done_by == "push" for o in unfinished):
            steps.append("Push your work, then check your progress to update the score.")
        elif steps:
            steps.append("Get every answer right in a goal's quiz to finish it.")
        elif not gaps.gaps:
            steps = ["Every skill this role asks for is proven in your code."]
        else:
            steps = ["Build a plan for your remaining gaps."]
        when = last["created_at"].astimezone(UTC).strftime("%-d %b %Y, %H:%M UTC")
        return c.Report(
            based_on=f"{last['repos_checked']} public repos, checked {when}",
            readiness=gaps.readiness,
            history=[
                c.ReadinessPoint(at=h["created_at"], readiness=h["readiness"]) for h in history
            ],
            acquired=[s for s in journey.skills if s.in_target_role and s.status == "proven"],
            in_progress=[o for o in objectives if o.status == "in_progress"],
            remaining_gaps=gaps.gaps,
            struggling={
                s.name: s.struggling_concepts for s in journey.skills if s.struggling_concepts
            },
            next_steps=steps,
        )


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _not_ready(message: str) -> AppError:
    return AppError(409, "not_ready", message)


def _merge(old: list[EvidenceRow], scans: list[RepoScan], existing: set[str]) -> list[EvidenceRow]:
    """New evidence for repos we read. Old evidence for the rest, unless the repo is gone."""
    read = {s.repo.name for s in scans if not s.failed}
    kept = [r for r in old if r.kind != "repo_file" or (r.repo in existing and r.repo not in read)]
    return kept + [e for s in scans for e in s.evidence]


def _accepted(rows: list[EvidenceRow]) -> dict[str, list[EvidenceRow]]:
    """Repo evidence that counts now, by repo."""
    found: dict[str, list[EvidenceRow]] = defaultdict(list)
    for r in rows:
        if r.repo and r.accepted:
            found[r.repo].append(r)
    return found


def _snapshot(repos: list[Repo]) -> dict[str, dict]:
    return {
        r.name: {
            k: v for k, v in asdict(r).items() if k in ("pushed_at", "language", "description")
        }
        for r in repos
    }


def _warnings(repos: list[Repo], scans: list[RepoScan]) -> list[str]:
    if not repos:
        return ["You have no public repos of your own, so nothing can be proven yet."]
    failed = [s.repo.name for s in scans if s.failed]
    return [f"We couldn't read {', '.join(failed)}. Try again later."] if failed else []


def _compare(before: list[c.Skill], after: list[c.Skill]) -> tuple[list[c.Flip], list[c.Flip]]:
    old = {s.id: s for s in before}
    new = {s.id: s for s in after}
    flips, regressions = [], []
    for sid in [*new, *(old.keys() - new.keys())]:
        was = old[sid].status if sid in old else "missing"
        now = new[sid].status if sid in new else "missing"
        if (was == "proven") == (now == "proven"):
            continue
        skill = new.get(sid) or old[sid]
        proof = next((e.id for e in skill.evidence if e.kind == "repo_file" and e.accepted), None)
        flip = c.Flip(
            skill_id=sid,
            skill=skill.name,
            from_=was,
            to=now,
            evidence_id=proof if now == "proven" else None,
        )
        (flips if now == "proven" else regressions).append(flip)
    return flips, regressions


def _public_question(q: dict) -> c.McqQuestion | c.CodeQuestion:
    if q["type"] == "mcq":
        return c.McqQuestion(**{k: q[k] for k in ("id", "type", "concept", "prompt", "options")})
    return c.CodeQuestion(**{k: q[k] for k in ("id", "type", "concept", "prompt", "starter")})


@lru_cache
def get_service() -> Service:
    settings = get_settings()
    return Service(
        settings,
        Store(make_pool(settings.database_url)),
        GitHub(settings.github_token),
        build_llm(settings),
        get_catalog(),
    )
