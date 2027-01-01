import io

import pytest
from reportlab.pdfgen.canvas import Canvas

from proofpath.catalog import get_catalog
from proofpath.documents import NamedSkill, parse_job, parse_resume, read_resume_pdf
from proofpath.errors import AppError

CATALOG = get_catalog()
JOB = """Platform Engineer
Requirements
- Docker and Kubernetes in production
- Debug Kubernetes networking
- Deep knowledge of Kubernetes
Nice to have
- Prometheus
- Experience with Temporal workflows
"""


def pdf(*pages: str, password: str | None = None) -> bytes:
    out = io.BytesIO()
    canvas = Canvas(out, encrypt=password)
    for page in pages:
        canvas.drawString(72, 720, page)
        canvas.showPage()
    canvas.save()
    return out.getvalue()


def by_id(requirements):
    return {r.skill_id: r for r in requirements}


def test_job_levels_mentions_and_weights():
    found = by_id(parse_job(JOB, CATALOG)[0])
    assert (found["docker"].level, found["docker"].weight) == ("required", 3.0)
    assert (found["kubernetes"].mentions, found["kubernetes"].weight) == (3, 4.0)
    assert (found["prometheus"].level, found["prometheus"].weight) == ("preferred", 1.5)


def test_model_can_add_a_skill_only_if_the_text_names_it():
    requirements, evidence = parse_job(
        JOB,
        CATALOG,
        [
            NamedSkill("Temporal", "- Experience with Temporal workflows", "preferred"),
            NamedSkill("Rust", "- Strong Rust skills", "required"),
            NamedSkill("Docker", "- Docker and Kubernetes in production", "required"),
        ],
    )
    found = by_id(requirements)
    assert found["temporal"].level == "preferred"
    assert "rust" not in found
    assert found["docker"].mentions == 1  # not counted twice
    assert {e.skill_id for e in evidence} == set(found)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("JavaScript", {"javascript"}),
        ("Java, C++ and C#", {"java", "cpp"}),
        ("I go to work and react quickly", set()),
        ("Go-to-market strategy, Spring 2024 semester", set()),
        ("Built Go services with Spring Boot", {"go", "spring-boot"}),
        ("React Native", set()),
        ("docker-compose and Docker", {"docker-compose", "docker"}),
        ("CI/CD with GitHub Actions", {"ci-cd", "github-actions"}),
        ("Node.js, Next.js", {"nodejs", "nextjs"}),
    ],
)
def test_skill_names_in_text(text, expected):
    assert set(CATALOG.find_skills(text)) == expected


def test_resume_finds_skills_outside_the_catalog_that_the_job_wants():
    requirements, _ = parse_job(JOB, CATALOG, [NamedSkill("Temporal", "Temporal", "preferred")])
    rows = parse_resume("Skills: Docker\nUsed temporal at work", CATALOG, requirements)
    assert {r.skill_id: r.quote for r in rows} == {
        "docker": "Skills: Docker",
        "temporal": "Used temporal at work",
    }


def test_reads_a_text_pdf():
    text = "Octo Dev. Skills: Docker, Kubernetes, AWS, Python and more besides."
    assert "Kubernetes" in read_resume_pdf(pdf(text))


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"PK\x03\x04 not a pdf", "resume_not_pdf"),
        (b"%PDF-1.7 broken", "resume_unreadable"),
        (pdf(""), "resume_no_text"),
        (pdf(*["page of text"] * 11), "resume_too_long"),
        (pdf("secret text", password="pw"), "resume_locked"),
    ],
)
def test_bad_pdfs_get_a_specific_error(data, code):
    with pytest.raises(AppError) as error:
        read_resume_pdf(data)
    assert error.value.code == code


def test_every_preset_role_parses():
    for role in CATALOG.roles.values():
        assert len(parse_job(role.description, CATALOG)[0]) >= 10
