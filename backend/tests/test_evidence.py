"""When a file counts as proof. Most cases copy something found in real repositories."""

import time
from datetime import UTC, datetime, timedelta

import pytest

from proofpath.catalog import get_catalog
from proofpath.evidence import EvidenceRow, confidence, derive_skills
from proofpath.github import BATCH_BYTES, BLOB_BATCH, GitHub, TreeFile, _batches
from proofpath.scanner import detect

from .fakes import ME, RECENT, FakeRepo

DOCKERFILE = "# build\nFROM node:22-slim\nCOPY . .\n"
K8S = "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\n"
WORKFLOW = "name: ci\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n"


def only(found, skill_id):
    rows = found.get(skill_id, [])
    assert len(rows) == 1, rows
    return rows[0]


def test_accepted_file_links_to_the_exact_line_at_a_fixed_commit(github, scan):
    github.put("app", "worker/Dockerfile", DOCKERFILE)
    e = only(scan(), "docker")
    assert e.accepted
    assert e.quote == "FROM node:22-slim"
    assert e.label == "app: worker/Dockerfile"
    prefix, _, rest = e.url.partition("/blob/")
    commit, _, tail = rest.partition("/")
    assert prefix == f"https://github.com/{ME}/app"
    assert len(commit) == 40
    assert tail == "worker/Dockerfile#L2"


@pytest.mark.parametrize("author", ["teammate", "claude"])
def test_file_committed_only_by_someone_else_is_rejected(github, scan, author):
    github.put("app", "Dockerfile", DOCKERFILE, by=author)
    e = only(scan(), "docker")
    assert not e.accepted
    assert ME in e.rejected_reason


def test_another_file_by_the_user_is_used_when_the_first_is_not_theirs(github, scan):
    github.put("app", "Dockerfile", DOCKERFILE, by="teammate")
    github.put("app", "worker/Dockerfile", DOCKERFILE)
    e = only(scan(), "docker")
    assert e.accepted and e.path == "worker/Dockerfile"


def test_forks_and_private_repos_are_never_read(github, scan):
    for name, flags in {"forked": {"fork": True}, "secret": {"private": True}}.items():
        github.repos[name] = FakeRepo({}, **flags)
        github.put(name, "Dockerfile", DOCKERFILE)
    assert scan() == {}
    assert not any("forked" in r or "secret" in r for r in github.requests)


@pytest.mark.parametrize(
    "folder",
    [
        "node_modules/x",
        "tests/fixtures/app",
        "vendor/x",
        "examples/a",
        "templates/k8s",
        "docs",
        "packages/a/__fixtures__/b",
        "dist",
    ],
)
def test_files_outside_project_code_are_ignored(github, scan, folder):
    github.put("app", f"{folder}/Dockerfile", DOCKERFILE)
    github.put("app", f"{folder}/deploy.yaml", K8S)
    assert scan() == {}


def test_filename_alone_proves_nothing(github, scan):
    github.put("app", "Dockerfile", "TODO: write this\n")
    github.put("app", "k8s/deployment.yaml", "replicas: 3\n")
    github.put("app", "k8s/kind-only.yaml", "kind: Deployment\n")
    assert scan() == {}


def test_react_folder_named_charts_is_not_helm(github, scan):
    github.put("app", "src/components/charts/Chart.jsx", "import { useState } from 'react'\n" * 90)
    found = scan()
    assert "helm" not in found
    assert found["react"][0].accepted


def test_workflow_outside_the_root_github_folder_is_not_ci(github, scan):
    github.put("app", "backend/.github/workflows/ci.yml", WORKFLOW)
    assert scan() == {}


def test_successful_ci_run_confirms_usage(github, scan):
    github.put("app", ".github/workflows/ci.yml", WORKFLOW)
    assert not only(scan(), "github-actions").usage_confirmed
    github.repos["app"].ci_passed = True
    assert only(scan(), "github-actions").usage_confirmed


def test_dependency_without_an_import_is_rejected(github, scan):
    github.put("app", "package.json", '{"dependencies": {"ioredis": "^5"}}')
    github.put("app", "src/index.js", "const app = makeApp();\nfunction makeApp() {}\n" * 60)
    e = only(scan(), "redis")
    assert not e.accepted
    assert e.path == "package.json"
    assert "no code that uses it" in e.rejected_reason


def test_dependency_with_an_import_is_accepted(github, scan):
    github.put("app", "package.json", '{"dependencies": {"ioredis": "^5"}}')
    github.put("app", "src/cache.ts", "import Redis from 'ioredis'\n" + "const x = 1\n" * 20)
    e = only(scan(), "redis")
    assert e.accepted and e.usage_confirmed and e.path == "src/cache.ts"


def test_a_few_lines_of_a_language_are_not_enough(github, scan):
    github.put("app", "hello.py", "def main():\n    print('hi')\n" * 5)
    assert "python" not in scan()
    github.put("app", "main.py", "def main():\n    print('hi')\n" * 100)
    assert only(scan(), "python").accepted


def test_real_code_is_shown_before_tests(github, scan):
    github.put("app", "tests/test_api.py", "import pandas as pd\ndef test_a():\n    pass\n" * 90)
    github.put("app", "report.py", "import pandas as pd\ndef build():\n    pass\n" * 10)
    assert only(scan(), "pandas").path == "report.py"


def test_an_unreadable_repo_is_failed_not_empty(github):
    from proofpath.github import GitHub
    from proofpath.scanner import Scanner

    github.put("good", "Dockerfile", DOCKERFILE)
    github.put("bad", "Dockerfile", DOCKERFILE)
    github.repos["bad"].down = True
    client = GitHub("t", transport=github.transport())
    scans = Scanner(client, get_catalog()).scan(client.repos(ME), ME, "U_me")
    assert {s.repo.name: s.failed for s in scans} == {"good": False, "bad": True}


def test_files_are_read_in_batches_without_losing_any(github):
    count = BLOB_BATCH * 2 + 1
    for i in range(count):
        github.put("app", f"src/f{i}.py", f"x = {i}")
    client = GitHub("token", transport=github.transport())
    (repo,) = client.repos(ME)
    texts = client.contents(repo, client.tree(repo, client.head(repo)))
    assert texts == {f"src/f{i}.py": f"x = {i}" for i in range(count)}
    assert github.requests.count("/graphql") == 3


def test_batches_are_limited_by_size_too():
    big, small = TreeFile("big", "1", BATCH_BYTES), TreeFile("small", "2", 10)
    assert _batches([small, small, big, small]) == [[small, small], [big], [small]]
    assert _batches([]) == []


def test_empty_repo_is_fine(github, scan):
    github.repos["empty"] = FakeRepo({})
    assert scan() == {}


@pytest.mark.parametrize(
    ("path", "text", "skill"),
    [
        ("a.py", "import numpy as np, pandas as pd\n", "pandas"),
        ("a.py", "from torch.utils.data import Dataset\n", "pytorch"),
        ("a.py", "from google import genai\n", None),
        ("a.py", "import redistribute\n", None),
        ("a.py", "# import redis\n", None),
        ("a.ipynb", '   "import pandas as pd\\n",\n', "pandas"),
        ("a.js", "const r = require('redis')\n", "redis"),
        ("a.js", "import x from 'redis-mock'\n", None),
        ("a.ts", "import { S3 } from '@aws-sdk/client-s3'\n", "aws"),
        ("A.java", "import org.springframework.web.bind.annotation.*;\n", "spring-boot"),
        ("main.tf", 'resource "aws_s3_bucket" "b" {\n', "aws"),
        ("main.tf", 'variable "x" {}\n', None),
    ],
)
def test_detection_by_content(path, text, skill):
    found = {h.skill_id for h in detect(path, text, get_catalog())} - {
        "python",
        "javascript",
        "typescript",
        "java",
        "terraform",
    }
    assert found == ({skill} if skill else set()) or skill in found


@pytest.mark.parametrize("text", ["\n" * 200_000, " " * 200_000, "a\n" * 100_000, "\t\n" * 90_000])
def test_hostile_files_do_not_hang_the_scanner(text):
    began = time.monotonic()
    for path in ("a.py", "a.ipynb", "a.js", "a.css", "a.html", "k.yaml", "Dockerfile", "n.sql"):
        detect(path, text, get_catalog())
    assert time.monotonic() - began < 5


# --- Status and confidence -------------------------------------------------------------------


def row(**changes) -> EvidenceRow:
    base = {
        "id": "ev_1",
        "skill_id": "docker",
        "kind": "repo_file",
        "label": "x",
        "quote": "y",
        "repo": "a",
        "authored_at": datetime.fromisoformat(RECENT),
    }
    return EvidenceRow(**(base | changes))


def test_confidence_adds_up():
    old = datetime.now(UTC) - timedelta(days=500)
    assert confidence([]) == 0
    assert confidence([row(authored_at=old)]) == 0.6
    assert confidence([row()]) == 0.7
    assert confidence([row(), row(repo="b")]) == 0.8
    assert confidence([row(usage_confirmed=True), row(repo="b"), row(repo="c")]) == 1.0
    assert confidence([row(source="model")]) == 0.6
    assert confidence([row(accepted=False, rejected_reason="no")]) == 0


def test_status_comes_from_evidence_only():
    resume = row(id="r", kind="resume_line", repo=None)
    rejected = row(accepted=False, rejected_reason="no")
    quiz = row(id="q", kind="quiz_answer", repo=None)

    def status(*rows):
        skills = derive_skills(list(rows), [], {})
        return skills[0].status if skills else None

    assert status(row(), resume) == "proven"
    assert status(resume, rejected, quiz) == "claimed"
    assert status(rejected) is None  # nobody asked about it
