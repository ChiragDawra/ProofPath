"""The model may propose evidence. Only our checks may accept it."""

import json

import httpx
import pytest

from proofpath.llm import LLM, Gemini

QUOTE = "await client.workflow.start(processOrder, { taskQueue: 'orders' })"
CODE = f"import {{ Client }} from '@temporalio/client'\nconst client = new Client()\n{QUOTE}\n"
JOB = "Requirements\n- Temporal workflows in production\n- Kubernetes"


@pytest.fixture
def model_prompts():
    return []


@pytest.fixture
def deep(api, github, service, start, model, model_prompts):
    """Run a profile where the model makes the given tool calls, and return what code answered."""

    def run(*calls: tuple[str, dict]):
        answers, queue = [], list(calls)

        def handler(request):
            model_prompts.append(json.loads(request.content)["contents"][0]["parts"][0]["text"])
            for part in json.loads(request.content)["contents"][-1]["parts"]:
                if "functionResponse" in part:
                    answers.append(part["functionResponse"]["response"])
            if not queue:
                return reply({"text": "done"})
            name, args = queue.pop(0)
            return reply({"functionCall": {"name": name, "args": args}})

        model.replies = [
            {
                "job_title": "",
                "skills": [
                    {
                        "name": "Temporal",
                        "quote": "- Temporal workflows in production",
                        "level": "required",
                    }
                ],
            }
        ]
        assert start(job_description=JOB, resume_text="Skills: Kubernetes").status_code == 201
        service.llm = LLM([Gemini("k", "m", transport=httpx.MockTransport(handler))])
        profile = api.post("/agent/profile").json()
        assert profile["deep_search"] == "done"
        return answers, {s["id"]: s for s in profile["skills"]}

    return run


def reply(part: dict) -> httpx.Response:
    content = {"role": "model", "parts": [part]}
    return httpx.Response(200, json={"candidates": [{"content": content, "finishReason": "STOP"}]})


def propose(**changes):
    args = {"skill_id": "temporal", "repo": "shop", "path": "src/orders.ts", "quote": QUOTE}
    return "propose_evidence", args | changes


def test_checked_proposal_proves_a_skill_outside_the_catalog(github, deep):
    github.put("shop", "src/orders.ts", CODE)
    answers, skills = deep(
        ("list_files", {"repo": "shop", "contains": "orders"}),
        ("read_file", {"repo": "shop", "path": "src/orders.ts"}),
        propose(path="src/orders.ts", quote="import { Client } from '@temporalio/client'"),
    )
    assert answers[0]["files"] == ["src/orders.ts"]
    assert "processOrder" in answers[1]["content"]
    assert answers[2] == {"accepted": True}
    temporal = skills["temporal"]
    assert (temporal["status"], temporal["confidence"]) == ("proven", 0.6)
    assert temporal["evidence"][0]["url"].endswith("/src/orders.ts#L1")


def test_code_search_finds_a_skill_no_file_is_named_after(github, deep, model_prompts):
    github.put("shop", "src/orders.ts", CODE)
    github.put("shop", "package.json", '{"dependencies": {"@temporalio/client": "1.0"}}')
    answers, _ = deep(
        ("list_files", {"repo": "shop", "contains": "temporal"}),
        ("search_code", {"repo": "shop", "text": "TEMPORALIO"}),
        ("search_code", {"repo": "shop (TypeScript)", "text": "temporal"}),
        ("search_code", {"repo": "shop", "text": " "}),
    )
    assert answers[0]["files"] == []
    line = "import { Client } from '@temporalio/client'"
    assert {"path": "src/orders.ts", "line": line} in answers[1]["matches"]
    assert "Use only the name" in answers[2]["error"]
    assert "at least 2" in answers[3]["error"]
    assert "name: Temporal | a dependency in: shop" in model_prompts[0]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"quote": "temporal.start() // I made this up"}, "not in the file"),
        ({"quote": QUOTE}, "does not mention Temporal"),
        ({"path": "src/missing.ts"}, "does not exist"),
        ({"path": "src/theirs.ts", "quote": "from '@temporalio/client'"}, "No commit"),
        ({"path": "docs/notes.ts", "quote": "from '@temporalio/client'"}, "not project code"),
        ({"path": "README.md", "quote": "We plan to use Temporal one day"}, "are not proof"),
        ({"path": "package.json", "quote": '"@temporalio/client": "1.0"'}, "are not proof"),
        ({"path": "src/todo.ts", "quote": "// TODO: move this to Temporal"}, "a comment"),
        ({"repo": "someone-else"}, "Unknown repo"),
        ({"skill_id": "rust"}, "Unknown repo or skill_id"),
        ({"skill_id": "kubernetes"}, "does not meet the rule"),
    ],
)
def test_bad_proposals_are_refused(github, deep, changes, reason):
    github.put("shop", "src/orders.ts", CODE)
    github.put("shop", "src/theirs.ts", CODE, by="teammate")
    github.put("shop", "docs/notes.ts", CODE)
    github.put("shop", "README.md", "We plan to use Temporal one day")
    github.put("shop", "package.json", '{\n"dependencies": {\n"@temporalio/client": "1.0"\n}}')
    github.put("shop", "src/todo.ts", "// TODO: move this to Temporal\nexport const x = 1\n")
    answers, skills = deep(propose(**changes))
    assert answers[0]["accepted"] is False
    assert reason in answers[0]["reason"]
    assert skills["temporal"]["status"] == "missing"


def test_model_found_evidence_is_checked_again_on_rescan(api, github, deep):
    github.put("shop", "src/orders.ts", CODE)
    deep(propose(quote="import { Client } from '@temporalio/client'"))
    github.put("shop", "README.md", "changed")
    github.push("shop")
    r = api.post("/agent/rescan").json()
    assert (r["repos_changed"], r["regressions"]) == (1, [])

    github.put("shop", "src/orders.ts", "const nothing = 1\n" * 20)
    github.push("shop")
    r = api.post("/agent/rescan").json()
    assert [f["skill_id"] for f in r["regressions"]] == ["temporal"]
