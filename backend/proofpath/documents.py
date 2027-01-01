"""Turns a resume and a job description into skills.

The resume is read only by this code. Its text is never sent to a model provider.
"""

import io
import re
from dataclasses import dataclass

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.utils.exceptions import PdfminerException

from .catalog import LEFT, RIGHT, Catalog, slug
from .contracts import Level
from .errors import AppError
from .evidence import EvidenceRow, Requirement, clean_quote, evidence_id
from .scoring import weight

MAX_PAGES = 10
MAX_EXTRA_REQUIREMENTS = 12
PREFERRED = re.compile(
    r"\b(nice[- ]to[- ]have|good[- ]to[- ]have|preferred|preferably|bonus|desirable|desired|"
    r"optional|ideally|is a plus|are a plus|a plus)\b",
    re.IGNORECASE,
)
REQUIRED_HEADING = re.compile(
    r"\b(requirements?|required|must[- ]have|qualifications|responsibilities|what you.ll do)\b",
    re.IGNORECASE,
)


def read_resume_pdf(data: bytes) -> str:
    if not data.startswith(b"%PDF"):
        raise AppError(
            422, "resume_not_pdf", "That file is not a PDF. Upload your resume as a PDF."
        )
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise AppError(
                    422, "resume_too_long", f"Your resume must be {MAX_PAGES} pages or fewer."
                )
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    except PdfminerException as exc:
        if isinstance(exc.args[0] if exc.args else None, PDFPasswordIncorrect):
            raise AppError(
                422, "resume_locked", "That PDF has a password. Upload one without a password."
            ) from exc
        raise AppError(
            422, "resume_unreadable", "We couldn't open that PDF. Try exporting it again."
        ) from exc
    if len(text.strip()) < 50:
        raise AppError(
            422,
            "resume_no_text",
            "That PDF has no readable text, so it may be a scan. Paste your resume text instead.",
        )
    return text.replace("\x00", "")


@dataclass(frozen=True)
class NamedSkill:
    """A skill the model found in a job description. Checked before use."""

    name: str
    quote: str
    level: Level


def parse_job(
    text: str, catalog: Catalog, suggested: list[NamedSkill] = ()
) -> tuple[list[Requirement], list[EvidenceRow]]:
    """What the job asks for. Code finds known skills and counts mentions. The model adds skills
    the catalog lacks, and only if the quoted line really is in the text."""
    levels: dict[str, Level] = {}
    mentions: dict[str, int] = {}
    lines: dict[str, str] = {}
    names: dict[str, str] = {}
    section: Level = "required"
    for line in text.splitlines():
        if not line.strip():
            continue
        found = catalog.find_skills(line)
        is_preferred = bool(PREFERRED.search(line))
        if not found and len(line.split()) <= 8:  # a heading
            if is_preferred:
                section = "preferred"
            elif REQUIRED_HEADING.search(line):
                section = "required"
        level: Level = "preferred" if is_preferred else section
        for skill_id in found:
            names[skill_id] = catalog.skills[skill_id].name
            mentions[skill_id] = mentions.get(skill_id, 0) + 1
            lines.setdefault(skill_id, line)
            # Required anywhere means required.
            if levels.get(skill_id) != "required":
                levels[skill_id] = level

    flat = " ".join(text.split()).lower()
    extra = 0
    for s in suggested:
        if " ".join(s.quote.split()).lower() not in flat or s.name.lower() not in flat:
            continue
        known = catalog.match_name(s.name)
        if known or (catalog.find_skills(s.name) and len(s.name.split()) <= 3):
            continue  # already counted above
        skill_id = slug(s.name)
        if not skill_id or skill_id in names or extra >= MAX_EXTRA_REQUIREMENTS:
            continue
        extra += 1
        names[skill_id] = s.name.strip()
        mentions[skill_id] = max(
            1, len(re.findall(LEFT + re.escape(s.name) + RIGHT, text, re.IGNORECASE))
        )
        levels[skill_id] = s.level
        lines[skill_id] = s.quote

    requirements = [
        Requirement(sid, names[sid], levels[sid], mentions[sid], weight(levels[sid], mentions[sid]))
        for sid in names
    ]
    evidence = [
        EvidenceRow(
            id=evidence_id(sid, "jd_line"),
            skill_id=sid,
            kind="jd_line",
            label="Job description",
            quote=clean_quote(lines[sid]),
        )
        for sid in names
    ]
    return requirements, evidence


def parse_resume(text: str, catalog: Catalog, requirements: list[Requirement]) -> list[EvidenceRow]:
    """Skills named in the resume: any in the catalog, plus others the job asks for."""
    found: dict[str, str] = {}
    extra = [
        (r.skill_id, re.compile(LEFT + re.escape(r.name) + RIGHT, re.IGNORECASE))
        for r in requirements
        if r.skill_id not in catalog.skills
    ]
    for line in text.splitlines():
        for skill_id in catalog.find_skills(line):
            found.setdefault(skill_id, line)
        for skill_id, pattern in extra:
            if pattern.search(line):
                found.setdefault(skill_id, line)
    return [
        EvidenceRow(
            id=evidence_id(sid, "resume_line"),
            skill_id=sid,
            kind="resume_line",
            label="Resume",
            quote=clean_quote(line),
        )
        for sid, line in found.items()
    ]
