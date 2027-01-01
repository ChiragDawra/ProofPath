"""Answers questions about the user's own journey, with a source for every claim."""

import json
import re

from ..contracts import ChatAnswer, Citation, GapResult, Journey
from ..llm import LLM, Guard, Output, data

NO_DATA = "I don't have data on that in your journey."
SYSTEM = (
    "You answer questions about one developer's learning journey, using only the journey data. Put "
    "the id of the item each claim rests on in square brackets right after it, like "
    "[ev_1a2b3c4d5e6f] or [obj_docker_1] or [skill:docker]. Every sentence that states a fact "
    "needs one. For the readiness score, hours or deadline, name and cite the skills or objectives "
    "behind the number. If the data does not answer the question, reply with exactly: "
    f"{NO_DATA} Use plain sentences, at most 120 words. Do not change or dispute a skill's status."
)
MARKER = re.compile(r"\s*\[([^\[\]]{1,120})\]")


class GuideAnswer(Output):
    answer: str


def snapshot(journey: Journey, gaps: GapResult) -> tuple[dict, dict[str, Citation]]:
    """What the model may see, and everything it may cite. Resume lines are left out."""
    sources: dict[str, Citation] = {}
    skills = []
    for s in journey.skills:
        sources[f"skill:{s.id}"] = Citation(
            id=s.id, kind="skill", label=f"{s.name}: {s.status}", url=None
        )
        evidence = []
        for e in s.evidence:
            sources[e.id] = Citation(id=e.id, kind="evidence", label=e.label, url=e.url)
            item = {"id": e.id, "source": e.label, "accepted": e.accepted}
            if e.kind != "resume_line":
                item["quote"] = e.quote
            if e.rejected_reason:
                item["why_not"] = e.rejected_reason
            evidence.append(item)
        skills.append(
            {
                "id": f"skill:{s.id}",
                "name": s.name,
                "status": s.status,
                "needed_for_role": s.in_target_role,
                "struggling_with": s.struggling_concepts,
                "evidence": evidence,
            }
        )
    weeks = []
    for w in journey.plan.weeks if journey.plan else []:
        for o in w.objectives:
            sources[o.id] = Citation(
                id=o.id, kind="objective", label=f"Week {w.number}: {o.goal}", url=None
            )
        weeks.append(
            {
                "week": w.number,
                "starts": w.starts_on.isoformat(),
                "objectives": [
                    {
                        "id": o.id,
                        "skill": o.skill,
                        "goal": o.goal,
                        "hours": o.hours,
                        "status": o.status,
                        "task": o.build_task.task if o.build_task else None,
                        "repo": o.build_task.repo if o.build_task else None,
                    }
                    for o in w.objectives
                ],
            }
        )
    return {
        "role": journey.role_title,
        "deadline": journey.deadline.isoformat(),
        "hours_per_week": journey.hours_per_week,
        "readiness_percent": gaps.readiness,
        "biggest_gaps": [
            {"skill": f"skill:{g.skill_id}", "points": g.points_available, "why": g.reason}
            for g in gaps.gaps
        ],
        "skills": skills,
        "plan": weeks,
    }, sources


def resolve_citations(text: str, sources: dict[str, Citation]) -> ChatAnswer:
    """Turn ids into numbered markers. Unknown ids go, and an answer with no source is replaced."""
    used: list[str] = []

    def replace(m: re.Match[str]) -> str:
        numbers = []
        for part in re.split(r"[,;\s]+", m.group(1).strip()):
            if part in sources:
                if part not in used:
                    used.append(part)
                numbers.append(f"[{used.index(part) + 1}]")
        return " " + "".join(numbers) if numbers else ""

    answer = MARKER.sub(replace, text).strip()
    if not used:
        return ChatAnswer(answer=NO_DATA, citations=[])
    return ChatAnswer(answer=answer, citations=[sources[i] for i in used])


def answer_question(
    llm: LLM, guard: Guard, journey: Journey, gaps: GapResult, question: str
) -> ChatAnswer:
    facts, sources = snapshot(journey, gaps)
    answer = llm.complete(
        GuideAnswer,
        SYSTEM,
        f"{data('journey', json.dumps(facts, separators=(',', ':')))}\n\n"
        f"{data('question', question)}",
        guard,
    )
    return resolve_citations(answer.answer, sources)
