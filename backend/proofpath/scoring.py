"""Readiness. Plain arithmetic, so the same inputs always give the same score."""

from .contracts import Gap, GapResult, Level, ScoreLine, Skill
from .evidence import Requirement

CLAIMED_CREDIT = 0.25


def weight(level: Level, mentions: int) -> float:
    return (3.0 if level == "required" else 1.5) + 0.5 * min(max(mentions, 1) - 1, 3)


def credit(skill: Skill) -> float:
    if skill.status == "proven":
        return round(0.6 + 0.4 * skill.confidence, 4)
    return CLAIMED_CREDIT if skill.status == "claimed" else 0.0


def _reason(req: Requirement, skill: Skill) -> str:
    level = "Required" if req.level == "required" else "Preferred"
    times = "once" if req.mentions == 1 else f"{req.mentions} times"
    rejected = next((e for e in skill.evidence if e.kind == "repo_file" and not e.accepted), None)
    if rejected:
        found = f"We found {rejected.label}, but it does not count: {rejected.rejected_reason}"
    elif skill.status == "claimed":
        found = "It is on your resume, but we found no evidence in your public code."
    else:
        found = "It is not on your resume, and we found no evidence in your public code."
    return f"{level}, mentioned {times}. {found}"


def score(requirements: list[Requirement], skills: list[Skill]) -> GapResult:
    by_id = {s.id: s for s in skills}
    total = sum(r.weight for r in requirements)
    lines, gaps = [], []
    for req in requirements:
        skill = by_id[req.skill_id]
        earned = credit(skill)
        lines.append(
            ScoreLine(
                skill_id=req.skill_id,
                skill=req.name,
                level=req.level,
                mentions=req.mentions,
                status=skill.status,
                confidence=skill.confidence,
                weight=req.weight,
                credit=earned,
                points=round(req.weight * earned, 2),
            )
        )
        if skill.status != "proven":
            gaps.append(
                Gap(
                    skill_id=req.skill_id,
                    skill=req.name,
                    weight=req.weight,
                    points_available=round(100 * req.weight * (1 - earned) / total),
                    reason=_reason(req, skill),
                    evidence_ids=[e.id for e in skill.evidence],
                )
            )
    points = sum(r.weight * credit(by_id[r.skill_id]) for r in requirements)
    return GapResult(
        readiness=round(100 * points / total) if total else 0,
        # A missing skill beats a claimed one of equal weight: there is more to gain.
        gaps=sorted(
            gaps, key=lambda g: (-g.weight, by_id[g.skill_id].status != "missing", g.skill)
        ),
        breakdown=sorted(lines, key=lambda x: (-x.weight, x.skill)),
    )
