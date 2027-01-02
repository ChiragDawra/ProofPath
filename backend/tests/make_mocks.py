"""Writes contracts/mocks/ by running a made-up journey through the real API.

Run after a contract change:  uv run pytest tests/make_mocks.py
The name keeps it out of normal test runs. The person, repos and commits are invented, so the
GitHub links in these files do not open.
"""

import json
from pathlib import Path

MOCKS = Path(__file__).parents[2] / "contracts" / "mocks"
PYTHON = "import boto3\n\n\ndef upload(path: str) -> None:\n    boto3.client('s3')\n" * 40
WORKFLOW = "name: ci\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
MANIFEST = "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: shop-api\n"
TASKS = {
    "kubernetes": ("shop-api", "Add a Deployment and a Service for the API server"),
    "kubernetes_2": ("shop-api", "Put an Ingress in front of the API server"),
    "kubernetes_3": ("shop-api", "Change the image tag, roll it out, then undo the rollout"),
    "helm": ("shop-api", "Turn the Kubernetes manifests into a chart with an image tag value"),
    "prometheus": ("shop-api", "Expose request counts at /metrics and add a scrape config"),
    "grafana": ("shop-api", "Add a dashboard that charts request rate and error rate"),
    "linux": ("home-server", "Add a systemd unit that restarts the backup job when it fails"),
    "linux_2": (
        "home-server",
        "Move the dashboard into its own systemd service that restarts itself",
    ),
    "nginx": ("home-server", "Add a server block that proxies to the dashboard"),
    "ansible": ("home-server", "Write a playbook that installs and configures Nginx"),
}
QUIZ = {
    "multiple_choice": [
        {
            "concept": "Services",
            "prompt": "Pods in a Deployment are replaced during a rollout, so their IPs change. "
            "How should another app in the cluster reach them?",
            "options": [
                "Through a Service, which keeps one stable address",
                "By reading the Pod IPs once at startup",
                "Through the name of the node they run on",
                "By giving every Pod a fixed IP in its manifest",
            ],
            "correct_option": 0,
            "explanation": "A Service has a stable address and sends traffic to whichever Pods "
            "match its selector.",
        },
        {
            "concept": "Services",
            "prompt": "A Service exists but requests to it time out, and it has no endpoints. "
            "What do you check first?",
            "options": [
                "Whether its selector matches the Pod labels",
                "Whether the cluster has an Ingress controller",
                "Whether the Deployment has more than one replica",
                "Whether the image tag is 'latest'",
            ],
            "correct_option": 0,
            "explanation": "No endpoints means no ready Pod matches the selector. Labels are the "
            "usual cause.",
        },
        {
            "concept": "Deployments",
            "prompt": "A new version crashes on start. What does a Deployment do by default?",
            "options": [
                "Stops the rollout and keeps old Pods serving",
                "Deletes all Pods and starts again",
                "Rolls back to the previous version by itself",
                "Sends half of the traffic to the broken Pods",
            ],
            "correct_option": 0,
            "explanation": "A rolling update waits for new Pods to be ready, so old Pods stay. "
            "Going back still needs 'kubectl rollout undo'.",
        },
        {
            "concept": "Pods",
            "prompt": "When does it make sense to put two containers in the same Pod?",
            "options": [
                "When one helps the other and they must run together",
                "When both are part of the same product",
                "When you want to scale them separately",
                "When they use the same base image",
            ],
            "correct_option": 0,
            "explanation": "Containers in a Pod share a network and a life cycle, and always scale "
            "together.",
        },
    ],
    "code": {
        "concept": "Ingress",
        "prompt": "Complete the rule so that requests to shop.example.com/api reach the Service "
        "shop-api on port 80.",
        "starter": "rules:\n  - host: shop.example.com\n    http:\n      paths:\n        # here\n",
        "model_answer": "- path: /api\n  pathType: Prefix\n  backend:\n    service:\n"
        "      name: shop-api\n      port:\n        number: 80",
    },
}


def test_write_mocks(api, github, start, model):
    github.put("shop-api", "Dockerfile", "FROM python:3.13-slim\nCOPY . .\n")
    github.put("shop-api", "src/storage.py", PYTHON)
    github.put("shop-api", ".github/workflows/ci.yml", WORKFLOW)
    github.put("shop-api", "infra/main.tf", 'resource "aws_s3_bucket" "files" {\n}\n')
    github.put("home-server", "Dockerfile", "FROM alpine:3.21\n")
    github.put("home-server", "backup.sh", "#!/usr/bin/env bash\nset -euo pipefail\n")
    github.put("team-project", "deploy/nginx.conf", "server {\n  listen 80;\n}\n", by="teammate")
    github.repos["shop-api"].ci_passed = True
    github.repos["shop-api"].pushed_at = "2026-12-20T10:00:00Z"

    def save(name: str, response) -> dict:
        assert response.is_success, response.text
        body = response.json()
        if "session_token" in body:
            body["session_token"] = "mock-session-token"
        (MOCKS / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
        return body

    MOCKS.mkdir(parents=True, exist_ok=True)
    resume = "Skills: Docker, Kubernetes, Terraform, AWS, Python\nSet up Nginx for a team project"
    save("journey-created", start(resume_text=resume))
    save("profile", api.post("/agent/profile"))
    save("gaps", api.post("/agent/gaps"))

    def write_plan(prompt: str) -> dict:
        written = []
        for line in prompt.split("- id: ")[1:]:
            oid, _, rest = line.partition(" | ")
            name = oid.removeprefix("obj_")
            repo, task = TASKS.get(name) or TASKS[name.rsplit("_", 1)[0]]
            goal = rest.split("goal: ")[1].split(" | ")[0]
            written.append({"id": oid, "goal": goal, "repo": repo, "task": task})
        return {"objectives": written}

    model.replies = [write_plan]
    plan = save("plan", api.post("/agent/plan"))
    k8s = next(o for w in plan["weeks"] for o in w["objectives"] if o["skill_id"] == "kubernetes")

    model.replies = [QUIZ]
    quiz = save("quiz", api.post("/agent/quiz", json={"objective_id": k8s["id"]}))
    right = {q["prompt"]: q["options"][0] for q in QUIZ["multiple_choice"]}
    answers = []
    for q in quiz["questions"]:
        if q["type"] == "code":
            answers.append({"question_id": q["id"], "code": QUIZ["code"]["model_answer"]})
        else:
            correct = q["options"].index(right[q["prompt"]])
            slip = q["concept"] == "Services"
            answers.append({"question_id": q["id"], "option": (correct + slip) % 4})
    model.replies = [{"correct": True, "explanation": "The path, type, name and port are right."}]
    save("grade", api.post(f"/agent/quiz/{quiz['id']}/grade", json={"answers": answers}))

    skills = {s["id"]: s for s in api.get("/journeys/current").json()["skills"]}
    docker = skills["docker"]["evidence"][0]["id"]
    nginx = next(e["id"] for e in skills["nginx"]["evidence"] if not e["accepted"])
    model.replies = [
        {
            "answer": f"Docker is proven by a Dockerfile you committed [{docker}]. Nginx is not: "
            f"the config in team-project has no commits from your account [{nginx}]. Kubernetes "
            f"is your biggest gap [skill:kubernetes], and your plan starts on it in week 1 "
            f"[{k8s['id']}]."
        }
    ]
    save("chat", api.post("/agent/chat", json={"message": "Why is Nginx not proven?"}))

    github.put("shop-api", "k8s/deployment.yaml", MANIFEST)
    github.push("shop-api")
    save("rescan", api.post("/agent/rescan"))
    save("journey", api.get("/journeys/current"))
    save("report", api.get("/journeys/current/report"))
    error = api.post("/agent/quiz", json={"objective_id": "obj_unknown"})
    (MOCKS / "error.json").write_text(json.dumps(error.json(), indent=2) + "\n")
