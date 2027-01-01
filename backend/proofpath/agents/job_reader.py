"""Finds skills in a job description that our catalog does not know."""

from typing import Literal

from ..documents import NamedSkill
from ..llm import LLM, Guard, Output, data

SYSTEM = (
    "You read job descriptions. List the concrete technical skills the job asks for: languages, "
    "tools, frameworks, platforms and protocols. Leave out soft skills, degrees, years of "
    "experience and company names. Copy each name and quote exactly as written."
)


class JobSkill(Output):
    name: str
    quote: str
    level: Literal["required", "preferred"]


class JobReading(Output):
    job_title: str
    skills: list[JobSkill]


def read_job(llm: LLM, guard: Guard, text: str) -> tuple[str | None, list[NamedSkill]]:
    """Job title, if the text has one, and the skills the model saw. Code checks both."""
    answer = llm.complete(
        JobReading,
        SYSTEM,
        "For each skill give its name, the one line it appears on as `quote`, and its level. Use "
        "an empty job_title if none is stated.\n\n" + data("job description", text),
        guard,
    )
    title = " ".join(answer.job_title.split())
    in_text = title.lower() in " ".join(text.split()).lower()
    return (
        title[:80] if title and in_text else None,
        [NamedSkill(s.name, s.quote, s.level) for s in answer.skills if 1 < len(s.name) <= 40],
    )
