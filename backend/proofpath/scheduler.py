"""Fits objectives into weeks, and moves them when things change. No model calls."""

from collections import defaultdict
from datetime import date, timedelta

from .catalog import Catalog
from .contracts import BuildTask, Gap, Objective, Plan, Resource, Unscheduled, Week

CHUNK_HOURS = 6
UNKNOWN_SKILL_HOURS = 6
REVIEW_HOURS = 1
NO_ROOM = "Does not fit before the deadline"


def order_gaps(gaps: list[Gap], catalog: Catalog) -> list[Gap]:
    """Most valuable first, but a skill comes after any prerequisite that is also a gap.

    We don't know what a skill outside the catalog builds on (Argo CD needs Kubernetes, say), so it
    comes after every catalog skill that matters at least as much.
    """
    by_id = {g.skill_id: g for g in gaps}
    ordered: list[Gap] = []
    placed: set[str] = set()

    def place(gap: Gap) -> None:
        if gap.skill_id in placed:
            return
        placed.add(gap.skill_id)
        skill = catalog.skills.get(gap.skill_id)
        needs = (
            skill.needs
            if skill
            else [
                g.skill_id for g in gaps if g.skill_id in catalog.skills and g.weight >= gap.weight
            ]
        )
        for need in needs:
            if need in by_id:
                place(by_id[need])
        ordered.append(gap)

    for gap in gaps:
        place(gap)
    return ordered


def draft_objectives(gaps: list[Gap], hours_per_week: int, catalog: Catalog) -> list[Objective]:
    """Objectives with template text, split so that each fits inside one week."""
    return [
        o
        for gap in order_gaps(gaps, catalog)
        for o in _draft_skill(gap.skill_id, gap.skill, hours_per_week, catalog)
    ]


def _draft_skill(
    skill_id: str, name: str, hours_per_week: int, catalog: Catalog
) -> list[Objective]:
    drafts = []
    size = min(CHUNK_HOURS, hours_per_week)
    skill = catalog.skills.get(skill_id)
    hours = skill.hours if skill else UNKNOWN_SKILL_HOURS
    goals = skill.goals if skill else (f"Learn the basics of {name} and use it once",)
    parts = -(-hours // size)
    for n in range(parts):
        at = min(n * len(goals) // parts, len(goals) - 1)
        drafts.append(
            Objective(
                id=f"obj_{skill_id}_{n + 1}",
                skill_id=skill_id,
                skill=name,
                kind="learn",
                goal=goals[at],
                hours=min(size, hours - n * size),
                status="todo",
                # Evidence in a repo shows the first goal. It says nothing about the later ones.
                done_by="push" if at == 0 else "quiz",
                resources=list(skill.resources) if skill else [],
                build_task=BuildTask(
                    repo=None,
                    task=skill.build_task if skill else f"Add a small feature that uses {name}",
                    proves_when=skill.proves_when
                    if skill
                    else f"Code that clearly uses {name} is on the default branch. "
                    "Build the skill map again to check it.",
                ),
            )
        )
    return drafts


def redraft(
    old: Plan | None, gaps: list[Gap], hours_per_week: int, catalog: Catalog
) -> list[Objective]:
    """Objectives for a new plan that keep what the user has started, finished or still owes.

    Open reviews come first. Skills proven since the last plan come last: their later goals are
    still worth doing, but they no longer raise the score.
    """
    drafts = draft_objectives(gaps, hours_per_week, catalog)
    if not old:
        return drafts
    earlier = {o.id: o for w in old.weeks for o in w.objectives}
    for i, o in enumerate(drafts):
        was = earlier.get(o.id)
        if was and was.status == "done":
            drafts[i] = was
        elif was:
            o.status = was.status
    open_skills = {g.skill_id for g in gaps}
    proven = {
        x.skill_id: x.skill
        for x in [*earlier.values(), *old.unscheduled]
        if x.skill_id not in open_skills
    }
    for skill_id, name in proven.items():
        for o in _draft_skill(skill_id, name, hours_per_week, catalog):
            kept = earlier.get(o.id, o)
            if kept.done_by == "push":
                kept.status = "done"
            drafts.append(kept)
    reviews = [o for o in earlier.values() if o.kind == "review" and o.status != "done"]
    return reviews + drafts


def empty_weeks(start: date, deadline: date, hours_per_week: int) -> list[Week]:
    weeks = []
    day = start
    while day < deadline:
        days = min((deadline - day).days, 7)
        weeks.append(
            Week(
                number=len(weeks) + 1,
                starts_on=day,
                hours=0,
                capacity=hours_per_week * days // 7,
                objectives=[],
            )
        )
        day += timedelta(days=7)
    return weeks


def _open_hours(week: Week) -> int:
    return sum(o.hours for o in week.objectives if o.status != "done")


def _refresh(plan: Plan) -> Plan:
    for week in plan.weeks:
        week.hours = _open_hours(week)
    return plan


def _leave_out(plan: Plan, objectives: list[Objective], reason: str = NO_ROOM) -> None:
    hours: dict[str, int] = defaultdict(int)
    names = {}
    for o in objectives:
        hours[o.skill_id] += o.hours
        names[o.skill_id] = o.skill
    for skill_id, extra in hours.items():
        existing = next((u for u in plan.unscheduled if u.skill_id == skill_id), None)
        if existing:
            existing.hours += extra
        else:
            plan.unscheduled.append(
                Unscheduled(skill_id=skill_id, skill=names[skill_id], hours=extra, reason=reason)
            )


def build_plan(
    objectives: list[Objective],
    start: date,
    deadline: date,
    hours_per_week: int,
    version: int,
    catalog: Catalog,
) -> Plan:
    plan = Plan(
        version=version,
        hours_per_week=hours_per_week,
        weeks=empty_weeks(start, deadline, hours_per_week),
        unscheduled=[],
    )
    last_week_of: dict[str, int] = {}
    blocked: set[str] = set()
    for o in objectives:
        if o.status == "done":  # takes no time, and stays visible as progress
            plan.weeks[0].objectives.append(o)
            continue
        skill = catalog.skills.get(o.skill_id)
        needs = [*(skill.needs if skill else ()), o.skill_id]
        # Never plan a skill before its prerequisites, or part 2 when part 1 did not fit.
        if any(n in blocked for n in needs):
            blocked.add(o.skill_id)
            _leave_out(plan, [o])
            continue
        earliest = max((last_week_of.get(n, 0) for n in needs), default=0)
        week = next(
            (w for w in plan.weeks[earliest:] if _open_hours(w) + o.hours <= w.capacity), None
        )
        if week is None:
            blocked.add(o.skill_id)
            _leave_out(plan, [o])
            continue
        week.objectives.append(o)
        last_week_of[o.skill_id] = week.number - 1
    return _refresh(plan)


def find_objective(plan: Plan, objective_id: str) -> Objective | None:
    return next((o for w in plan.weeks for o in w.objectives if o.id == objective_id), None)


def add_review(
    plan: Plan, objective: Objective, concepts: list[str], easier: Resource | None
) -> list[str]:
    """Add a review session after a weak quiz, and move the least important work to make room."""
    changes = []
    review = next(
        (
            o
            for w in plan.weeks
            for o in w.objectives
            if o.kind == "review" and o.skill_id == objective.skill_id and o.status != "done"
        ),
        None,
    )
    if review:
        new = [c for c in concepts if c not in review.concepts]
        if new:
            review.concepts += new
            review.goal = _review_goal(review.concepts)
            changes.append(f"Added {_join(new)} to your {objective.skill} review.")
        return changes

    at = next((i for i, w in enumerate(plan.weeks) if objective in w.objectives), 0)
    later = [i for i in range(at + 1, len(plan.weeks)) if plan.weeks[i].capacity >= REVIEW_HOURS]
    target = later[0] if later else at
    done = sum(
        o.kind == "review" and o.skill_id == objective.skill_id
        for w in plan.weeks
        for o in w.objectives
    )
    review = Objective(
        id=f"obj_{objective.skill_id}_review_{done + 1}",
        skill_id=objective.skill_id,
        skill=objective.skill,
        kind="review",
        goal=_review_goal(concepts),
        hours=REVIEW_HOURS,
        status="todo",
        done_by="quiz",
        concepts=list(concepts),
        resources=[easier] if easier else [],
        build_task=None,
    )
    plan.weeks[target].objectives.insert(0, review)
    changes.append(
        f"Added a {REVIEW_HOURS}-hour {objective.skill} review to week {target + 1}: "
        f"{_join(concepts)}."
    )
    changes += _make_room(plan, target)
    _refresh(plan)
    return changes


def _make_room(plan: Plan, start: int) -> list[str]:
    changes = []
    for i in range(start, len(plan.weeks)):
        week = plan.weeks[i]
        while _open_hours(week) > week.capacity:
            # Objectives are stored most important first, so the last open one moves.
            movable = next(
                (o for o in reversed(week.objectives) if o.kind == "learn" and o.status == "todo"),
                None,
            )
            if movable is None:
                break
            week.objectives.remove(movable)
            if i + 1 < len(plan.weeks) and plan.weeks[i + 1].capacity >= movable.hours:
                reviews = sum(o.kind == "review" for o in plan.weeks[i + 1].objectives)
                plan.weeks[i + 1].objectives.insert(reviews, movable)
                changes.append(f"Moved '{movable.goal}' to week {i + 2}.")
            else:
                _leave_out(plan, [movable])
                changes.append(f"'{movable.goal}' no longer fits before your deadline.")
    return changes


def apply_statuses(plan: Plan, proven: set[str], catalog: Catalog) -> list[str]:
    """Match objectives to what is now proven. Returns the ids that were just completed.

    A push only finishes the goal it can show. Later goals and reviews wait for their quiz.
    """
    completed = []
    for week in plan.weeks:
        for o in week.objectives:
            if o.done_by != "push":
                continue
            if o.skill_id in proven and o.status != "done":
                o.status = "done"
                completed.append(o.id)
            elif o.skill_id not in proven and o.status == "done":
                o.status = "todo"  # the evidence was removed
    planned = {o.id for w in plan.weeks for o in w.objectives}
    for u in plan.unscheduled:
        if u.skill_id in proven:
            u.hours = sum(
                o.hours
                for o in _draft_skill(u.skill_id, u.skill, plan.hours_per_week, catalog)
                if o.done_by == "quiz" and o.id not in planned
            )
    plan.unscheduled = [u for u in plan.unscheduled if u.hours]
    _refresh(plan)
    return completed


def _review_goal(concepts: list[str]) -> str:
    return f"Go over {_join(concepts)} again, then retake the quiz"


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
