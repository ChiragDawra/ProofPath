"""The whole journey through the HTTP API, with a fake GitHub and a fake model."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from proofpath.agents.guide import NO_DATA

from .test_evidence import DOCKERFILE, K8S

RESUME = "Skills: Docker, Kubernetes, AWS, Python"


def quiz_reply(concepts):
    """A valid quiz whose right answer is always the option 'right N'."""
    return {
        "multiple_choice": [
            {
                "concept": concepts[i % len(concepts)],
                "prompt": f"Question {i}?",
                "options": [f"wrong {i}a", f"right {i}", f"wrong {i}b", f"wrong {i}c"],
                "correct_option": 1,
                "explanation": f"Because {i}.",
            }
            for i in range(4)
        ],
        "code": {
            "concept": concepts[0],
            "prompt": "Write it.",
            "starter": "# here",
            "model_answer": "done()",
        },
    }


@pytest.fixture
def planned(api, github, start):
    """Onboarding finished, with Docker proven."""
    github.put("app", "Dockerfile", DOCKERFILE)
    assert start().status_code == 201
    for step in ("profile", "gaps", "plan"):
        r = api.post(f"/agent/{step}")
        assert r.status_code == 200, r.text
    return api


def skills(api):
    return {s["id"]: s for s in api.get("/journeys/current").json()["skills"]}


def objectives(api):
    plan = api.get("/journeys/current").json()["plan"]
    return [o for w in plan["weeks"] for o in w["objectives"]]


def test_onboarding_to_plan(api, github, start):
    github.put("app", "Dockerfile", DOCKERFILE)
    created = start().json()
    assert created["journey"]["stage"] == "created"
    assert created["journey"]["gaps"] is None
    assert skills(api)["docker"]["status"] == "claimed"

    profile = api.post("/agent/profile").json()
    assert profile["repos_checked"] == 1
    assert profile["deep_search"] == "skipped"  # the fake provider has no tool support
    found = {s["id"]: s["status"] for s in profile["skills"]}
    assert (found["docker"], found["kubernetes"], found["helm"]) == ("proven", "claimed", "missing")

    gaps = api.post("/agent/gaps").json()
    assert 0 < gaps["readiness"] < 100
    assert gaps["gaps"][0]["skill_id"] == "kubernetes" or gaps["gaps"][0]["weight"] >= 3
    assert "docker" not in {g["skill_id"] for g in gaps["gaps"]}

    plan = api.post("/agent/plan").json()
    assert plan["version"] == 1
    assert all(w["hours"] <= w["capacity"] for w in plan["weeks"])
    assert api.get("/journeys/current").json()["stage"] == "planned"


def test_steps_must_run_in_order(api, start):
    start()
    for path in ("/agent/gaps", "/agent/plan", "/agent/rescan"):
        r = api.post(path)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "not_ready"), path
    assert api.get("/journeys/current/report").status_code == 409


def test_rescan_proves_a_skill_and_updates_everything(planned, github):
    github.put("app", "k8s/api.yaml", K8S)
    github.push("app")
    r = planned.post("/agent/rescan").json()
    assert (r["repos_checked"], r["repos_changed"]) == (1, 1)
    assert [(f["skill_id"], f["from"], f["to"]) for f in r["flips"]] == [
        ("kubernetes", "claimed", "proven")
    ]
    assert r["readiness_after"] > r["readiness_before"]
    assert r["objectives_completed"] == ["obj_kubernetes_1"]
    proof = skills(planned)["kubernetes"]["evidence"][0]
    assert proof["id"] == r["flips"][0]["evidence_id"]
    assert proof["url"].endswith("/k8s/api.yaml#L2")
    left = [o for o in objectives(planned) if o["skill_id"] == "kubernetes"]
    assert [(o["status"], o["done_by"]) for o in left] == [
        ("done", "push"),
        ("todo", "quiz"),
        ("todo", "quiz"),
    ]


def test_rescan_reads_only_changed_repos(planned, github):
    github.put("other", "main.tf", 'resource "aws_s3_bucket" "b" {\n')
    planned.post("/agent/rescan")
    github.requests.clear()
    r = planned.post("/agent/rescan").json()
    assert (r["repos_changed"], r["flips"], r["regressions"]) == (0, [], [])
    assert r["readiness_before"] == r["readiness_after"]
    assert github.requests == ["/users/octo-dev", "/users/octo-dev/repos"]


def test_deleted_evidence_is_a_regression(planned, github):
    del github.repos["app"].files["Dockerfile"]
    github.put("app", "README.md", "hello")
    github.push("app")
    r = planned.post("/agent/rescan").json()
    assert [(f["skill_id"], f["to"]) for f in r["regressions"]] == [("docker", "claimed")]
    assert r["readiness_after"] < r["readiness_before"]


def test_deleted_repo_takes_its_evidence_with_it(planned, github):
    github.put("other", "README.md", "x")
    del github.repos["app"]
    assert [f["skill_id"] for f in planned.post("/agent/rescan").json()["regressions"]] == [
        "docker"
    ]


def test_unreadable_repo_keeps_its_evidence_and_is_tried_again(planned, github):
    github.put("other", "main.tf", 'resource "aws_s3_bucket" "b" {\n')
    github.put("app", "k8s/api.yaml", K8S)
    github.push("app")
    github.repos["app"].down = True
    r = planned.post("/agent/rescan").json()
    assert r["regressions"] == []
    assert "app" in r["warnings"][0]
    assert skills(planned)["docker"]["status"] == "proven"
    github.repos["app"].down = False
    assert [f["skill_id"] for f in planned.post("/agent/rescan").json()["flips"]] == ["kubernetes"]


def test_github_outage_changes_nothing(planned, github):
    before = planned.get("/journeys/current").json()
    github.rate_limited = True
    r = planned.post("/agent/rescan")
    assert (r.status_code, r.json()["error"]["code"]) == (429, "github_rate_limited")
    assert planned.get("/journeys/current").json() == before
    github.rate_limited = False
    assert planned.post("/agent/rescan").status_code == 200  # the lock was released


def first_open(api, skill="kubernetes"):
    return next(o for o in objectives(api) if o["skill_id"] == skill and o["status"] == "todo")


def take_quiz(api, model, objective, wrong_concepts=(), code_correct=True):
    from proofpath.catalog import get_catalog

    concepts = objective["concepts"] or list(get_catalog().skills[objective["skill_id"]].concepts)
    model.replies = [quiz_reply(concepts)]
    quiz = api.post("/agent/quiz", json={"objective_id": objective["id"]})
    assert quiz.status_code == 200, quiz.text
    quiz = quiz.json()
    answers = []
    for q in quiz["questions"]:
        if q["type"] == "code":
            answers.append({"question_id": q["id"], "code": "my code"})
            continue
        right = next(i for i, o in enumerate(q["options"]) if o.startswith("right"))
        pick = (right + 1) % 4 if q["concept"] in wrong_concepts else right
        answers.append({"question_id": q["id"], "option": pick})
    model.replies = [{"correct": code_correct, "explanation": "ok"}]
    return quiz, api.post(f"/agent/quiz/{quiz['id']}/grade", json={"answers": answers})


def test_quiz_hides_answers_until_graded(planned, model):
    quiz, graded = take_quiz(planned, model, first_open(planned))
    text = json.dumps(quiz)
    for secret in ("correct", "explanation", "model_answer", "Because", "done()"):
        assert secret not in text
    result = graded.json()["result"]
    assert (result["score"], result["total"]) == (5, 5)
    assert result["struggling_added"] == []


def test_weak_quiz_changes_the_plan_but_not_the_score(planned, model):
    before = planned.get("/journeys/current").json()
    objective = first_open(planned)
    _, graded = take_quiz(planned, model, objective, wrong_concepts=["Services"])
    body = graded.json()
    assert body["result"]["struggling_added"] == ["Services"]
    assert body["plan"]["version"] == before["plan"]["version"] + 1
    assert all(w["hours"] <= w["capacity"] for w in body["plan"]["weeks"])
    review = next(
        o for w in body["plan"]["weeks"] for o in w["objectives"] if o["kind"] == "review"
    )
    assert review["concepts"] == ["Services"] and review["resources"]
    assert body["plan_changes"]

    after = planned.get("/journeys/current").json()
    assert after["gaps"]["readiness"] == before["gaps"]["readiness"]
    assert skills(planned)["kubernetes"]["struggling_concepts"] == ["Services"]
    assert skills(planned)["kubernetes"]["status"] == "claimed"


def test_passing_the_review_clears_the_struggle(planned, model):
    take_quiz(planned, model, first_open(planned), wrong_concepts=["Services"])
    review = next(o for o in objectives(planned) if o["kind"] == "review")
    _, graded = take_quiz(planned, model, review)
    assert graded.json()["result"]["struggling_cleared"] == ["Services"]
    review = next(o for o in objectives(planned) if o["kind"] == "review")
    assert review["status"] == "done"
    assert skills(planned)["kubernetes"]["struggling_concepts"] == []


def test_a_later_goal_is_finished_by_its_quiz(planned, model, github):
    github.put("app", "k8s/api.yaml", K8S)
    github.push("app")
    planned.post("/agent/rescan")
    later = first_open(planned)
    assert later["id"] == "obj_kubernetes_2"

    _, graded = take_quiz(planned, model, later, wrong_concepts=["Services"])
    status = {o["id"]: o["status"] for o in objectives(planned)}
    assert status["obj_kubernetes_2"] == "in_progress"
    assert status["obj_kubernetes_review_1"] == "todo"

    _, graded = take_quiz(planned, model, later)
    assert any("finished" in change for change in graded.json()["plan_changes"])
    status = {o["id"]: o["status"] for o in objectives(planned)}
    assert status["obj_kubernetes_2"] == "done"
    assert status["obj_kubernetes_3"] == "todo"

    assert planned.post("/agent/plan").status_code == 200
    status = {o["id"]: o["status"] for o in objectives(planned)}
    assert (status["obj_kubernetes_1"], status["obj_kubernetes_2"]) == ("done", "done")
    assert status["obj_kubernetes_3"] == "todo"


def test_a_quiz_cannot_finish_the_goal_that_needs_code(planned, model):
    first = first_open(planned)
    assert first["done_by"] == "push"
    _, graded = take_quiz(planned, model, first)
    assert graded.json()["result"]["score"] == 5
    assert next(o for o in objectives(planned) if o["id"] == first["id"])["status"] == "in_progress"
    assert skills(planned)["kubernetes"]["status"] == "claimed"


def test_quiz_is_graded_once(planned, model):
    quiz, first = take_quiz(planned, model, first_open(planned))
    assert first.status_code == 200
    again = planned.post(f"/agent/quiz/{quiz['id']}/grade", json={"answers": []})
    assert again.json()["error"]["code"] == "quiz_already_graded"


def test_grading_without_a_model_saves_nothing(planned, model):
    model.replies = [quiz_reply(["Pods", "Deployments", "Services", "Ingress"])]
    body = {"objective_id": first_open(planned)["id"]}
    quiz = planned.post("/agent/quiz", json=body).json()
    answers = {"answers": [{"question_id": "q5", "code": "my code"}]}
    r = planned.post(f"/agent/quiz/{quiz['id']}/grade", json=answers)
    assert (r.status_code, r.json()["error"]["retryable"]) == (503, True)
    assert skills(planned)["kubernetes"]["struggling_concepts"] == []
    model.replies = [{"correct": True, "explanation": "ok"}]
    assert planned.post(f"/agent/quiz/{quiz['id']}/grade", json=answers).status_code == 200


def test_quiz_stuck_on_one_concept_is_refused(planned, model):
    model.replies = [quiz_reply(["Pods"]), quiz_reply(["Pods"])]
    r = planned.post("/agent/quiz", json={"objective_id": first_open(planned)["id"]})
    assert r.status_code == 503
    assert "Spread the questions" in model.prompts[-1]


def test_chat_cites_sources_and_drops_invented_ones(planned, model):
    proof = skills(planned)["docker"]["evidence"][0]
    model.replies = [{"answer": f"Docker is proven [{proof['id']}]. Also Rust [ev_made_up]."}]
    r = planned.post("/agent/chat", json={"message": "Is Docker proven?"}).json()
    assert r["answer"] == "Docker is proven [1]. Also Rust."
    assert [(c["id"], c["url"]) for c in r["citations"]] == [(proof["id"], proof["url"])]


def test_chat_without_a_valid_source_says_so(planned, model):
    model.replies = [{"answer": "You will surely get the job [ev_nope]."}]
    r = planned.post("/agent/chat", json={"message": "Will I get hired?"}).json()
    assert r == {"answer": NO_DATA, "citations": []}


def test_resume_text_is_never_sent_to_a_model(api, github, start, model):
    github.put("app", "Dockerfile", DOCKERFILE)
    job = "Requirements\n- Kubernetes and Docker in production every day"
    start(job_description=job, resume_text=f"{RESUME}\nCall me on 555-0100 zebra")
    for step in ("profile", "gaps", "plan"):
        api.post(f"/agent/{step}")
    model.replies = [{"answer": "x [skill:docker]"}]
    api.post("/agent/chat", json={"message": "hi"})
    assert len(model.prompts) >= 3
    assert not any(x in p for p in model.prompts for x in ("zebra", "555-0100", RESUME))


def test_report(planned, github):
    github.put("app", "k8s/api.yaml", K8S)
    github.push("app")
    planned.post("/agent/rescan")
    r = planned.get("/journeys/current/report").json()
    checked = datetime.strptime(r["based_on"].split("checked ")[1], "%d %b %Y, %H:%M UTC")
    assert abs(datetime.now(UTC).replace(tzinfo=None) - checked) < timedelta(minutes=5)
    assert {s["id"] for s in r["acquired"]} == {"docker", "kubernetes"}
    assert len(r["history"]) == 2
    assert r["history"][1]["readiness"] == r["readiness"]
    assert r["next_steps"]


def test_model_text_is_used_only_with_real_repos(api, github, start, model):
    github.put("app", "Dockerfile", DOCKERFILE)
    start()
    api.post("/agent/profile")
    api.post("/agent/gaps")

    def reply(repo):
        def write(prompt):
            ids = [x.split(" |")[0] for x in prompt.split("- id: ")[1:]]
            return {
                "objectives": [
                    {
                        "id": i,
                        "goal": "Deploy the app somewhere",
                        "repo": repo,
                        "task": "Change one file",
                    }
                    for i in ids
                ]
            }

        return write

    model.replies = [reply("not-mine"), reply("app")]
    api.post("/agent/plan")
    first = objectives(api)[0]
    assert (first["goal"], first["build_task"]["repo"]) == ("Deploy the app somewhere", "app")
    assert "not in the repository list" in model.prompts[-1]
    assert first["build_task"]["proves_when"]


def test_custom_job_uses_the_model_for_unknown_skills(start, model):
    job = "Platform Engineer\nRequirements\n- Docker\n- Temporal workflows in production"
    model.replies = [
        {
            "job_title": "Platform Engineer",
            "skills": [
                {
                    "name": "Temporal",
                    "quote": "- Temporal workflows in production",
                    "level": "required",
                },
                {"name": "COBOL", "quote": "- COBOL", "level": "required"},
            ],
        }
    ]
    journey = start(job_description=job).json()["journey"]
    assert journey["role"] == "custom" and journey["role_title"] == "Platform Engineer"
    assert {s["id"] for s in journey["skills"] if s["in_target_role"]} == {"docker", "temporal"}


def test_custom_job_still_works_without_a_model(start):
    r = start(job_description="Requirements: Docker and Kubernetes in production").json()
    assert r["warnings"]
    assert {s["id"] for s in r["journey"]["skills"] if s["in_target_role"]} == {
        "docker",
        "kubernetes",
    }


@pytest.mark.parametrize(
    ("changes", "status", "code"),
    [
        ({"github_username": "nobody"}, 404, "github_user_not_found"),
        ({"github_username": "../etc"}, 422, "github_username_invalid"),
        ({"deadline": "2027-01-04"}, 422, "deadline_invalid"),
        ({"deadline": "2030-01-01"}, 422, "deadline_invalid"),
        ({"hours_per_week": 0}, 422, "invalid_input"),
        ({"resume_text": "  "}, 422, "resume_missing"),
        ({"role": "custom"}, 422, "job_missing"),
        (
            {"job_description": "We want a kind and friendly person to join us"},
            422,
            "job_no_skills",
        ),
    ],
)
def test_bad_input_gets_a_specific_error(start, changes, status, code):
    r = start(**changes)
    assert (r.status_code, r.json()["error"]["code"]) == (status, code)


def test_invalid_input_is_not_echoed_back(api):
    r = api.post("/journeys", data={"hours_per_week": "my private text", "deadline": "x"})
    assert r.status_code == 422 and "private" not in r.text


def test_session_is_required_and_separate(planned, start):
    mine = planned.headers["Authorization"]
    start()
    assert planned.get("/journeys/current").json()["stage"] == "created"
    for bad in ("Bearer nope", "Bearer ", "Basic x"):
        r = planned.get("/journeys/current", headers={"Authorization": bad})
        assert (r.status_code, r.json()["error"]["code"]) == (401, "not_signed_in")
    r = planned.get("/journeys/current", headers={"Authorization": mine})
    assert r.json()["stage"] == "planned"


def test_delete_removes_everything(planned, pool):
    assert planned.delete("/journeys/current").status_code == 204
    assert planned.get("/journeys/current").status_code == 401
    with pool.connection() as conn:
        for table in ("journeys", "skills", "evidence", "plans", "scans", "events"):
            assert conn.execute(f"select count(*) as n from {table}").fetchone()["n"] == 0, table


def test_second_click_is_told_to_wait(planned, service):
    jid = service.authenticate(planned.headers["Authorization"].split()[1])
    with service._locked(jid):
        r = planned.post("/agent/rescan")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "already_running")


def test_account_without_repos_still_gets_a_plan(api, start):
    start()
    r = api.post("/agent/profile").json()
    assert r["repos_checked"] == 0 and r["warnings"]
    api.post("/agent/gaps")
    assert api.post("/agent/plan").json()["weeks"][0]["objectives"]


def test_unexpected_error_hides_details(planned, service, monkeypatch):
    def boom(_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(service, "report", boom)
    r = planned.get("/journeys/current/report")
    assert r.status_code == 500 and "secret" not in r.text
