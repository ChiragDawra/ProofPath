"""JSON contracts shared with the frontend.

These models are the source of truth. `scripts/export_contracts.py` turns them into
`contracts/openapi.json`, which generates the frontend's TypeScript types.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["proven", "claimed", "missing"]
EvidenceKind = Literal["repo_file", "resume_line", "jd_line", "quiz_answer"]
Role = Literal["cloud_devops", "sde", "ai_ml", "custom"]
Level = Literal["required", "preferred"]
Stage = Literal["created", "profiled", "scored", "planned"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# --- Skill map -----------------------------------------------------------------------------


class Evidence(Contract):
    id: str
    kind: EvidenceKind
    label: str = Field(description="Short text for a chip or link, e.g. 'PatchProof: Dockerfile'")
    url: str | None = Field(description="Set for repo_file only. Opens the exact file and line.")
    quote: str = Field(description="The line the evidence rests on")
    accepted: bool = Field(description="False when the file was found but failed a check")
    rejected_reason: str | None = None


class Skill(Contract):
    id: str
    name: str
    status: Status
    confidence: float = Field(ge=0, le=1, description="Strength of the code evidence, 0 if none")
    in_target_role: bool = Field(description="True if the job asks for this skill")
    struggling_concepts: list[str] = []
    evidence: list[Evidence] = []


class ProfileResult(Contract):
    skills: list[Skill]
    repos_checked: int
    deep_search: Literal["done", "skipped", "not_needed"] = Field(
        description="Whether the model searched repos for evidence the rules missed"
    )
    warnings: list[str] = Field(default=[], description="Show these to the user")


# --- Readiness and gaps --------------------------------------------------------------------


class ScoreLine(Contract):
    skill_id: str
    skill: str
    level: Level
    mentions: int
    status: Status
    confidence: float
    weight: float
    credit: float = Field(ge=0, le=1)
    points: float = Field(description="weight x credit")


class Gap(Contract):
    skill_id: str
    skill: str
    weight: float
    points_available: int = Field(description="Readiness points still to gain, rounded")
    reason: str
    evidence_ids: list[str]


class GapResult(Contract):
    readiness: int = Field(ge=0, le=100)
    gaps: list[Gap] = Field(description="Most valuable first")
    breakdown: list[ScoreLine] = Field(description="How the score was worked out")


# --- Plan ----------------------------------------------------------------------------------


class Resource(Contract):
    title: str
    url: str
    level: Literal["beginner", "intermediate"]


class BuildTask(Contract):
    repo: str | None = Field(description="One of the user's repos, or null for a new one")
    task: str
    proves_when: str = Field(description="What a re-scan needs to see")


class Objective(Contract):
    id: str
    skill_id: str
    skill: str
    kind: Literal["learn", "review"]
    goal: str
    hours: int
    status: Literal["todo", "in_progress", "done"]
    done_by: Literal["push", "quiz"] = Field(
        default="push",
        description="What finishes it: a push that proves the skill, or a quiz with no mistakes",
    )
    concepts: list[str] = Field(default=[], description="Review objectives: what to go over")
    resources: list[Resource] = Field(description="Empty if the skill is not in our catalog")
    build_task: BuildTask | None = Field(description="Null for review objectives")


class Week(Contract):
    number: int
    starts_on: date
    hours: int = Field(description="Hours of work still to do this week")
    capacity: int = Field(description="Hours available. Lower in a part week before the deadline.")
    objectives: list[Objective]


class Unscheduled(Contract):
    skill_id: str
    skill: str
    hours: int
    reason: str


class Plan(Contract):
    version: int
    hours_per_week: int
    weeks: list[Week]
    unscheduled: list[Unscheduled]


# --- Quiz ----------------------------------------------------------------------------------


class McqQuestion(Contract):
    id: str
    type: Literal["mcq"]
    concept: str
    prompt: str
    options: list[str]


class CodeQuestion(Contract):
    id: str
    type: Literal["code"]
    concept: str
    prompt: str
    starter: str


class Quiz(Contract):
    id: str
    objective_id: str
    skill_id: str
    questions: list[McqQuestion | CodeQuestion]


class QuizRequest(Contract):
    objective_id: str = Field(max_length=100)


class SubmittedAnswer(Contract):
    question_id: str = Field(max_length=10)
    option: int | None = Field(default=None, ge=0, le=3, description="For mcq, 0 to 3")
    code: str | None = Field(default=None, max_length=5000, description="For code questions")


class GradeRequest(Contract):
    answers: list[SubmittedAnswer] = Field(max_length=10)


class GradedAnswer(Contract):
    question_id: str
    concept: str
    correct: bool
    correct_option: int | None
    explanation: str
    evidence_id: str


class QuizResult(Contract):
    quiz_id: str
    score: int
    total: int
    answers: list[GradedAnswer]
    struggling_added: list[str]
    struggling_cleared: list[str]


class GradeResponse(Contract):
    result: QuizResult
    plan: Plan
    plan_changes: list[str] = Field(description="Plain sentences to show the user")


# --- Re-scan -------------------------------------------------------------------------------


class Flip(Contract):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)

    skill_id: str
    skill: str
    from_: Status = Field(alias="from")
    to: Status
    evidence_id: str | None


class RescanResult(Contract):
    repos_checked: int
    repos_changed: int
    readiness_before: int
    readiness_after: int
    flips: list[Flip] = Field(description="Skills that moved up to proven")
    regressions: list[Flip] = Field(description="Skills whose evidence disappeared")
    objectives_completed: list[str]
    warnings: list[str] = Field(default=[], description="Show these to the user")


# --- Chat and report -----------------------------------------------------------------------


class ChatRequest(Contract):
    message: str = Field(min_length=1, max_length=1000)


class Citation(Contract):
    id: str
    kind: Literal["evidence", "skill", "objective"]
    label: str
    url: str | None


class ChatAnswer(Contract):
    answer: str = Field(description="Contains markers like [1] that match citations in order")
    citations: list[Citation]


class ReadinessPoint(Contract):
    at: datetime
    readiness: int


class Report(Contract):
    based_on: str
    readiness: int
    history: list[ReadinessPoint]
    acquired: list[Skill]
    in_progress: list[Objective]
    remaining_gaps: list[Gap]
    struggling: dict[str, list[str]] = Field(description="Skill name to concepts")
    next_steps: list[str]


# --- Journey -------------------------------------------------------------------------------


class Journey(Contract):
    github_username: str
    role: Role
    role_title: str
    hours_per_week: int
    deadline: date
    stage: Stage = Field(description="How far onboarding has got. Resume from the next step.")
    created_at: datetime
    last_scanned_at: datetime | None
    skills: list[Skill]
    gaps: GapResult | None
    plan: Plan | None


class JourneyCreated(Contract):
    session_token: str = Field(description="Shown once. Send it as a bearer token.")
    journey: Journey
    warnings: list[str] = []


class ErrorBody(Contract):
    code: str
    message: str
    retryable: bool


class ErrorResponse(Contract):
    error: ErrorBody
