"""In-memory stand-ins for GitHub and the model, so tests need no network and no keys."""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx

ME = "octo-dev"
RECENT = (datetime.now(UTC) - timedelta(days=20)).isoformat()


@dataclass
class FakeFile:
    text: str
    authors: dict[str, str] = field(default_factory=lambda: {ME: RECENT})


@dataclass
class FakeRepo:
    files: dict[str, FakeFile]
    pushed_at: str = "2026-12-01T00:00:00Z"
    fork: bool = False
    private: bool = False
    language: str = "Python"
    ci_passed: bool = False
    down: bool = False


def sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


class FakeGitHub:
    """Answers the same REST and GraphQL requests our client sends."""

    def __init__(self, repos: dict[str, FakeRepo] | None = None):
        self.repos = repos or {}
        self.requests: list[str] = []
        self.files_read: list[str] = []
        self.unreadable: set[str] = set()
        self.rate_limited = False

    def put(self, repo: str, path: str, text: str, by: str = ME, when: str = RECENT) -> None:
        r = self.repos.setdefault(repo, FakeRepo({}))
        r.files[path] = FakeFile(text, {by: when})

    def push(self, repo: str) -> None:
        self.repos[repo].pushed_at = datetime.now(UTC).isoformat()

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append(path)
        if self.rate_limited:
            return httpx.Response(403, headers={"x-ratelimit-remaining": "0"})
        if path == "/graphql":
            return self._graphql(json.loads(request.content))
        if m := re.fullmatch(r"/users/([^/]+)", path):
            if m[1].lower() != ME:
                return httpx.Response(404)
            return httpx.Response(200, json={"login": ME, "node_id": "U_me"})
        if path == f"/users/{ME}/repos":
            return httpx.Response(200, json=[self._repo(n, r) for n, r in self.repos.items()])
        m = re.fullmatch(rf"/repos/{ME}/([^/]+)/(.+)", path)
        assert m, path
        repo = self.repos[m[1]]
        if repo.down:
            return httpx.Response(451)
        if m[2].startswith("commits/"):
            if not repo.files:
                return httpx.Response(409)
            return httpx.Response(200, json={"sha": sha(m[1] + repo.pushed_at)})
        if m[2].startswith("git/trees/"):
            tree = [
                {"path": p, "type": "blob", "sha": sha(p + f.text), "size": len(f.text)}
                for p, f in repo.files.items()
            ]
            return httpx.Response(200, json={"tree": tree, "truncated": False})
        assert m[2] == "actions/runs", path
        return httpx.Response(200, json={"total_count": int(repo.ci_passed)})

    @staticmethod
    def _repo(name: str, r: FakeRepo) -> dict:
        return {
            "name": name,
            "owner": {"login": ME},
            "default_branch": "main",
            "pushed_at": r.pushed_at,
            "size": 10,
            "language": r.language,
            "description": f"About {name}",
            "fork": r.fork,
            "private": r.private,
        }

    def _graphql(self, body: dict) -> httpx.Response:
        v = body["variables"]
        repo = self.repos[v["name"]]
        if "o0" in v:
            blobs = {sha(p + f.text): f.text for p, f in repo.files.items()}
            paths = {sha(p + f.text): p for p, f in repo.files.items()}
            asked = [paths[oid] for k, oid in v.items() if re.fullmatch(r"o\d+", k)]
            if self.unreadable & set(asked):
                return httpx.Response(502)
            self.files_read += [f"{v['name']}/{p}" for p in asked]
            out = {
                f"f{k[1:]}": {"text": blobs[oid], "isTruncated": False}
                for k, oid in v.items()
                if re.fullmatch(r"o\d+", k)
            }
            return httpx.Response(200, json={"data": {"repository": out}})
        assert v["user"] == "U_me"
        history = {}
        for k, path in v.items():
            if re.fullmatch(r"p\d+", k):
                when = repo.files[path].authors.get(ME)
                history[f"h{k[1:]}"] = {"nodes": [{"committedDate": when}] if when else []}
        return httpx.Response(200, json={"data": {"repository": {"object": history}}})


class FakeModel:
    """A provider that answers from a list, or by calling a function with the prompt."""

    name = "fake"

    def __init__(self):
        self.replies: list = []
        self.prompts: list[str] = []

    def json(self, system: str, user: str, schema: dict, effort: str) -> str:
        self.prompts.append(user)
        reply = self.replies.pop(0) if self.replies else httpx.ConnectError("no reply set")
        if callable(reply):
            reply = reply(user)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)
