"""Writes goals and build tasks that fit the user's own repos. Code has already set the schedule."""

from ..contracts import Plan
from ..llm import LLM, BadOutput, Guard, Output, data

SYSTEM = (
    "You write study objectives for a developer. Each objective has a skill, a number of hours and "
    "a draft. Rewrite the draft so it is concrete and fits this person. The goal is one sentence "
    "that starts with a verb and fits the hours. The task is one small change to one of their "
    "repositories that would show the skill in real code: name the file to add or change and what "
    "goes in it. Choose a repo where the skill makes "
    "sense, or null if none fits. When a skill has several objectives, each must build on the last."
)
MAX_GOAL, MAX_TASK = 140, 220


class WrittenObjective(Output):
    id: str
    goal: str
    repo: str | None
    task: str


class WrittenPlan(Output):
    objectives: list[WrittenObjective]


def personalize(llm: LLM, guard: Guard, plan: Plan, role: str, repos: dict[str, dict]) -> None:
    """Replace template text in place. Hours, order, links and proof rules are not the model's."""
    targets = {
        o.id: o for w in plan.weeks for o in w.objectives if o.build_task and o.status != "done"
    }
    if not targets:
        return

    def check(answer: WrittenPlan) -> None:
        if {o.id for o in answer.objectives} != set(targets):
            raise BadOutput("Return every objective id exactly once.")
        for o in answer.objectives:
            if o.repo is not None and o.repo not in repos:
                raise BadOutput(f"'{o.repo}' is not in the repository list.")
            if not 10 <= len(o.goal) <= MAX_GOAL or not 10 <= len(o.task) <= MAX_TASK:
                raise BadOutput(
                    f"Keep goals under {MAX_GOAL} characters and tasks under {MAX_TASK}."
                )

    drafts = "\n".join(
        f"- id: {o.id} | skill: {o.skill} | hours: {o.hours} | goal: {o.goal} | "
        f"task: {o.build_task.task} | counts as proof: {o.build_task.proves_when}"
        for o in targets.values()
        if o.build_task
    )
    listed = "\n".join(
        f"- repo: {name} | language: {info.get('language') or 'unknown'} | "
        f"about: {info.get('description') or ''}"[:200]
        for name, info in repos.items()
    )
    answer = llm.complete(
        WrittenPlan,
        SYSTEM,
        f"{data('target role', role)}\n\nObjectives:\n{drafts}\n\n{data('repositories', listed)}",
        guard,
        effort="medium",
        check=check,
    )
    for written in answer.objectives:
        objective = targets[written.id]
        objective.goal = written.goal.strip()
        if objective.build_task:
            objective.build_task.repo = written.repo
            objective.build_task.task = written.task.strip()
