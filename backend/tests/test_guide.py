"""What the chat model is shown."""

from proofpath.agents.guide import NO_DATA, answer_question
from proofpath.contracts import ChatAnswer, Evidence, GapResult, Journey, Skill
from proofpath.llm import LLM

from .fakes import FakeModel


def evidence(n: int, **changes) -> Evidence:
    values = {
        "id": f"ev_{n:012x}",
        "kind": "repo_file",
        "label": f"some-repo-{n}: src/module/file_{n}.py",
        "quote": "x" * 200,
        "url": "https://github.com/me/r/blob/" + "a" * 40 + "/f#L1",
        "accepted": True,
        "rejected_reason": None,
    }
    return Evidence.model_validate(values | changes)


def ask(journey_json: dict, skills: list[Skill], *replies: str) -> tuple[ChatAnswer, FakeModel]:
    journey = Journey.model_validate(journey_json).model_copy(update={"skills": skills})
    model = FakeModel()
    model.replies = [{"answer": r} for r in replies]
    gaps = GapResult(readiness=50, gaps=[], breakdown=[])
    return answer_question(LLM([model]), lambda: None, journey, gaps, "How am I doing?"), model


def prompt_for(journey_json: dict, skills: list[Skill]) -> str:
    return ask(journey_json, skills, NO_DATA)[1].prompts[0]


DOCKER = Skill(id="docker", name="Docker", status="missing", confidence=0, in_target_role=True)


def test_an_answer_without_sources_gets_one_more_try(start):
    journey = start().json()["journey"]
    answer, model = ask(journey, [DOCKER], "You are at 50%.", "You are at 50% [skill:docker].")
    assert [c.label for c in answer.citations] == ["Docker: missing"]
    assert "cites no ids" in model.prompts[1]

    answer, _ = ask(journey, [DOCKER], "You are at 50%.", "You are still at 50%.")
    assert answer.answer == NO_DATA


def test_no_data_is_not_asked_again(start):
    answer, model = ask(start().json()["journey"], [DOCKER], NO_DATA)
    assert (answer.answer, len(model.prompts)) == (NO_DATA, 1)


def test_a_big_account_still_fits_the_groq_free_tier(start):
    skills = [
        Skill(
            id=f"skill-{n}",
            name=f"Skill {n}",
            status="proven",
            confidence=0.9,
            in_target_role=n < 12,
            evidence=[evidence(n * 100 + i) for i in range(10)],
        )
        for n in range(45)
    ]
    # Groq refuses requests over 8,000 tokens, and JSON like this runs at about 3 characters each.
    assert len(prompt_for(start().json()["journey"], skills)) < 18_000


def test_resume_lines_are_never_sent(start):
    line = evidence(1, kind="resume_line", label="Resume", quote="Worked at Secret Corp", url=None)
    skills = [
        Skill(
            id="docker",
            name="Docker",
            status="claimed",
            confidence=0,
            in_target_role=True,
            evidence=[line],
        )
    ]
    assert "Secret Corp" not in prompt_for(start().json()["journey"], skills)
