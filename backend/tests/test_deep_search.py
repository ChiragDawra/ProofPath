"""The model may propose evidence. Only our checks may accept it."""

import json

import httpx
import pytest

from proofpath.agents.profiler import _mentions
from proofpath.llm import LLM, Gemini

QUOTE = "await client.workflow.start(processOrder, { taskQueue: 'orders' })"
CODE = f"import {{ Client }} from '@temporalio/client'\nconst client = new Client()\n{QUOTE}\n"
JOB = "Requirements\n- Temporal workflows in production\n- Kubernetes"


@pytest.fixture
def model_prompts():
    return []


@pytest.fixture
def deep(api, github, service, start, model, model_prompts):
    """Run a profile where the model makes these tool calls at once. Returns code's answers."""

    def run(*calls: tuple[str, dict]):
        answers, queue = [], list(calls)

        def handler(request):
            model_prompts.append(json.loads(request.content)["contents"][0]["parts"][0]["text"])
            for part in json.loads(request.content)["contents"][-1]["parts"]:
                if "functionResponse" in part:
                    answers.append(part["functionResponse"]["response"])
            if not queue:
                return reply({"text": "done"})
            parts = [{"functionCall": {"name": name, "args": args}} for name, args in queue]
            queue.clear()
            return reply(*parts)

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


def reply(*parts: dict) -> httpx.Response:
    content = {"role": "model", "parts": list(parts)}
    return httpx.Response(200, json={"candidates": [{"content": content, "finishReason": "STOP"}]})


def propose(**changes):
    args = {"skill_id": "temporal", "repo": "shop", "path": "src/orders.ts", "quote": QUOTE}
    return "propose_evidence", args | changes


def test_checked_proposal_proves_a_skill_outside_the_catalog(github, deep):
    github.put("shop", "src/orders.ts", CODE)
    answers, skills = deep(
        ("list_files", {"contains": "orders"}),
        ("read_file", {"repo": "shop", "path": "src/orders.ts"}),
        propose(path="src/orders.ts", quote="import { Client } from '@temporalio/client'"),
    )
    assert answers[0]["files"] == {"shop": ["src/orders.ts"]}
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
    assert answers[0]["files"] == {}
    line = "import { Client } from '@temporalio/client'"
    assert answers[1]["matches"] == [{"repo": "shop", "path": "src/orders.ts", "line": line}]
    assert "Use only the name" in answers[2]["error"]
    assert "at least 2" in answers[3]["error"]
    assert "name: Temporal | a dependency in: shop" in model_prompts[0]


def test_one_search_covers_every_repo_and_leaves_out_mere_mentions(github, deep):
    github.put("shop", "src/orders.ts", CODE)
    github.put("shop", "README.md", "Temporal is great")
    github.put("shop", "package.json", '{"dependencies": {"@temporalio/client": "1.0"}}')
    github.put("blog", "deploy/worker.ini", "# temporal goes here\nqueue = temporal-main\n")
    answers, _ = deep(("search_code", {"text": "temporal"}))
    found = {(m["repo"], m["path"], m["line"]) for m in answers[0]["matches"]}
    assert found == {
        ("shop", "src/orders.ts", "import { Client } from '@temporalio/client'"),
        ("blog", "deploy/worker.ini", "queue = temporal-main"),
    }


def test_the_model_starts_with_lines_from_files_the_user_committed(github, deep, model_prompts):
    github.put("shop", "src/orders.ts", CODE)
    github.put("shop", "src/theirs.ts", "import { Worker } from '@temporalio/worker'", by="mate")
    github.put("shop", "src/todo.ts", "// TODO: move this to Temporal\nexport const x = 1\n")
    github.put("shop", "README.md", "We plan to use Temporal one day")
    github.put("shop", "k8s.ts", "export const note = 'kubernetes is not used here'\n" * 4)
    deep()
    leads = model_prompts[0].split('<data name="lines already found">')[1].split("</data>")[0]
    assert leads.strip() == (
        "- skill_id: temporal | repo: shop | path: src/orders.ts"
        " | line: import { Client } from '@temporalio/client'"
    )


def test_no_file_is_downloaded_twice(github, deep):
    github.put("shop", "src/orders.ts", CODE)
    github.put("shop", "deploy/worker.ini", "queue = temporal-main")
    quote = "import { Client } from '@temporalio/client'"
    answers, _ = deep(
        ("search_code", {"text": "temporal", "repo": "shop"}),
        ("read_file", {"repo": "shop", "path": "src/orders.ts"}),
        propose(quote=quote),
    )
    assert answers[2] == {"accepted": True}
    assert sorted(github.files_read) == ["shop/deploy/worker.ini", "shop/src/orders.ts"]


def test_search_continues_when_github_will_not_send_more_files(github, deep):
    github.put("shop", "src/orders.ts", CODE)
    github.put("shop", "deploy/worker.ini", "queue = temporal-main")
    github.unreadable = {"deploy/worker.ini"}
    answers, skills = deep(
        ("search_code", {"text": "temporal"}),
        propose(quote="import { Client } from '@temporalio/client'"),
    )
    assert [m["path"] for m in answers[0]["matches"]] == ["src/orders.ts"]
    assert skills["temporal"]["status"] == "proven"


@pytest.mark.parametrize(
    ("name", "text", "matches"),
    [
        ("Argo CD", "image: argo-cd", True),
        ("Argo CD", "repo: argocd", True),
        ("Argo CD", "cargo\ncd app", False),
        ("Zod", 'import { z } from "zod"', True),
        ("Git", "const digit = 1", False),
        ("C++", "set(CMAKE_C++_FLAGS)", True),
    ],
)
def test_skill_names_match_however_code_spells_them(name, text, matches):
    assert bool(_mentions(name).search(text)) is matches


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
