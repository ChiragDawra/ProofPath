"""Evidence records, and the code that turns them into skill statuses.

A status is never stored by choice. It is always worked out from evidence, so nothing (including
the model) can mark a skill Proven directly.
"""

import hashlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .contracts import Evidence, EvidenceKind, Level, Skill, Status

RECENT = timedelta(days=365)
MODEL_FOUND_CAP = 0.6
MAX_QUOTE = 200


@dataclass(frozen=True)
class EvidenceRow:
    id: str
    skill_id: str
    kind: EvidenceKind
    label: str
    quote: str
    accepted: bool = True
    rejected_reason: str | None = None
    source: str = "rule"
    repo: str | None = None
    path: str | None = None
    url: str | None = None
    authored_at: datetime | None = None
    usage_confirmed: bool = False

    def public(self) -> Evidence:
        return Evidence(
            id=self.id,
            kind=self.kind,
            label=self.label,
            url=self.url,
            quote=self.quote,
            accepted=self.accepted,
            rejected_reason=self.rejected_reason,
        )


@dataclass(frozen=True)
class Requirement:
    skill_id: str
    name: str
    level: Level
    mentions: int
    weight: float


def evidence_id(*parts: str) -> str:
    """Stable, so the same file keeps the same id between scans."""
    return "ev_" + hashlib.sha256("|".join(parts).encode()).hexdigest()[:12]


def clean_quote(line: str) -> str:
    return " ".join(line.replace("\x00", "").split())[:MAX_QUOTE]


def confidence(rows: list[EvidenceRow], now: datetime | None = None) -> float:
    """Strength of accepted repo evidence. See docs/04-system-design.md."""
    accepted = [r for r in rows if r.kind == "repo_file" and r.accepted]
    if not accepted:
        return 0.0
    if all(r.source == "model" for r in accepted):
        return MODEL_FOUND_CAP
    now = now or datetime.now(UTC)
    repos = len({r.repo for r in accepted})
    tenths = 6
    tenths += any(r.authored_at and now - r.authored_at <= RECENT for r in accepted)
    tenths += (repos >= 2) + (repos >= 3)
    tenths += any(r.usage_confirmed for r in accepted)
    return tenths / 10


def status_of(rows: list[EvidenceRow]) -> Status:
    if any(r.kind == "repo_file" and r.accepted for r in rows):
        return "proven"
    if any(r.kind == "resume_line" for r in rows):
        return "claimed"
    return "missing"


STATUS_ORDER = {"proven": 0, "claimed": 1, "missing": 2}
KIND_ORDER = {"repo_file": 0, "resume_line": 1, "jd_line": 2, "quiz_answer": 3}


def derive_skills(
    rows: list[EvidenceRow],
    requirements: list[Requirement],
    names: dict[str, str],
    struggles: dict[str, list[str]] | None = None,
    now: datetime | None = None,
) -> list[Skill]:
    by_skill: dict[str, list[EvidenceRow]] = defaultdict(list)
    for row in rows:
        by_skill[row.skill_id].append(row)
    wanted = {r.skill_id for r in requirements}
    skills = []
    for skill_id in by_skill.keys() | wanted:
        mine = by_skill[skill_id]
        status = status_of(mine)
        # Code that failed the checks, for a skill nobody asked about, is noise.
        if status == "missing" and skill_id not in wanted:
            continue
        mine = sorted(mine, key=lambda r: (KIND_ORDER[r.kind], not r.accepted, r.label))
        skills.append(
            Skill(
                id=skill_id,
                name=names.get(skill_id, skill_id),
                status=status,
                confidence=confidence(mine, now),
                in_target_role=skill_id in wanted,
                struggling_concepts=(struggles or {}).get(skill_id, []),
                evidence=[r.public() for r in mine],
            )
        )
    return sorted(
        skills, key=lambda s: (not s.in_target_role, STATUS_ORDER[s.status], s.name.lower())
    )
