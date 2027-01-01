"""Read-only GitHub client.

REST for listing repos and trees. GraphQL for file contents and commit history, because one
request can cover many files.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

import httpx

from .errors import AppError

USERNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
BLOB_BATCH = 30
BATCH_BYTES = 1_500_000
PARALLEL_BATCHES = 4
MAX_CONNECTIONS = 24  # GitHub allows 100 at once
HISTORY_BATCH = 20


@dataclass(frozen=True)
class Repo:
    owner: str
    name: str
    default_branch: str
    pushed_at: str
    language: str | None
    description: str | None


@dataclass(frozen=True)
class TreeFile:
    path: str
    sha: str
    size: int


def github_unavailable(detail: str = "GitHub did not respond.") -> AppError:
    return AppError(502, "github_unavailable", f"{detail} Try again in a minute.", retryable=True)


def _batches(files: list[TreeFile]) -> list[list[TreeFile]]:
    """Groups small enough, in files and in bytes, for GitHub to answer quickly."""
    groups: list[list[TreeFile]] = []
    size = 0
    for f in files:
        if not groups or len(groups[-1]) == BLOB_BATCH or size + f.size > BATCH_BYTES:
            groups.append([])
            size = 0
        groups[-1].append(f)
        size += f.size
    return groups


class GitHub:
    def __init__(self, token: str, *, transport: httpx.BaseTransport | None = None):
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "proofpath",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._has_token = bool(token)
        self._http = httpx.Client(
            base_url="https://api.github.com",
            headers=headers,
            # Normal answers take about 1 second. Waiting for a free connection is not a failure.
            timeout=httpx.Timeout(10, pool=60),
            transport=transport,
            limits=httpx.Limits(max_connections=MAX_CONNECTIONS),
        )

    def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        for attempt in range(3):
            try:
                r = self._http.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if attempt == 2:
                    raise github_unavailable() from exc
            else:
                limited = r.status_code == 429 or (
                    r.status_code == 403
                    and (
                        r.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in r.headers
                    )
                )
                if limited:
                    raise AppError(
                        429,
                        "github_rate_limited",
                        "GitHub's request limit is used up. Try again later.",
                        retryable=True,
                    )
                if r.status_code < 500:
                    return r
                if attempt == 2:
                    raise github_unavailable()
            time.sleep(0.5 * 2**attempt)
        raise AssertionError("unreachable")

    def _get(self, url: str, **params) -> httpx.Response:
        r = self._send("GET", url, params=params or None)
        if r.status_code == 401:
            raise AppError(503, "github_token_invalid", "The server's GitHub token is not valid.")
        return r

    def user(self, username: str) -> tuple[str, str]:
        """Canonical login and node id."""
        if not USERNAME.match(username):
            raise AppError(422, "github_username_invalid", "That is not a valid GitHub username.")
        r = self._get(f"/users/{username}")
        if r.status_code == 404:
            raise AppError(
                404,
                "github_user_not_found",
                f"No GitHub user called '{username}'. Check the spelling.",
            )
        if r.status_code != 200:
            raise github_unavailable()
        return r.json()["login"], r.json()["node_id"]

    def repos(self, login: str) -> list[Repo]:
        """Public repos this user owns, without forks."""
        found: list[Repo] = []
        for page in range(1, 11):
            r = self._get(f"/users/{login}/repos", type="owner", per_page=100, page=page)
            if r.status_code != 200:
                raise github_unavailable()
            batch = r.json()
            found += [
                Repo(
                    owner=item["owner"]["login"],
                    name=item["name"],
                    default_branch=item["default_branch"],
                    pushed_at=item["pushed_at"] or "",
                    language=item["language"],
                    description=item["description"],
                )
                for item in batch
                if not item["fork"] and not item["private"]
            ]
            if len(batch) < 100:
                break
        return found

    def head(self, repo: Repo) -> str | None:
        """Latest commit on the default branch. None for an empty repo."""
        r = self._get(f"/repos/{repo.owner}/{repo.name}/commits/{repo.default_branch}")
        if r.status_code in (404, 409, 422):
            return None
        if r.status_code != 200:
            raise github_unavailable()
        return r.json()["sha"]

    def tree(self, repo: Repo, commit: str) -> list[TreeFile]:
        r = self._get(f"/repos/{repo.owner}/{repo.name}/git/trees/{commit}", recursive=1)
        if r.status_code != 200:
            raise github_unavailable()
        return [
            TreeFile(t["path"], t["sha"], t.get("size", 0))
            for t in r.json()["tree"]
            if t["type"] == "blob"
        ]

    def ci_succeeded(self, repo: Repo) -> bool:
        r = self._get(f"/repos/{repo.owner}/{repo.name}/actions/runs", status="success", per_page=1)
        return r.status_code == 200 and r.json().get("total_count", 0) > 0

    def _graphql(self, query: str, variables: dict) -> dict:
        if not self._has_token:
            raise AppError(503, "github_token_missing", "The server has no GitHub token set.")
        r = self._send("POST", "/graphql", json={"query": query, "variables": variables})
        if r.status_code == 401:
            raise AppError(503, "github_token_invalid", "The server's GitHub token is not valid.")
        if r.status_code != 200:
            raise github_unavailable()
        body = r.json()
        # A partial answer would look like missing evidence, so treat any error as a failure.
        if body.get("errors") or not (body.get("data") or {}).get("repository"):
            raise github_unavailable("GitHub returned an incomplete answer.")
        return body["data"]["repository"]

    def contents(self, repo: Repo, files: list[TreeFile]) -> dict[str, str]:
        """Text of each file by path. Binary and oversized files are left out."""
        batches = _batches(files)
        if len(batches) < 2:
            return self._read_batch(repo, batches[0]) if batches else {}
        texts: dict[str, str] = {}
        with ThreadPoolExecutor(PARALLEL_BATCHES) as pool:
            for part in pool.map(lambda batch: self._read_batch(repo, batch), batches):
                texts |= part
        return texts

    def _read_batch(self, repo: Repo, batch: list[TreeFile]) -> dict[str, str]:
        fields = " ".join(
            f"f{i}: object(oid: $o{i}) {{ ... on Blob {{ text isTruncated }} }}"
            for i in range(len(batch))
        )
        declared = "".join(f", $o{i}: GitObjectID!" for i in range(len(batch)))
        data = self._graphql(
            f"query($owner: String!, $name: String!{declared}) "
            f"{{ repository(owner: $owner, name: $name) {{ {fields} }} }}",
            {"owner": repo.owner, "name": repo.name}
            | {f"o{i}": f.sha for i, f in enumerate(batch)},
        )
        texts = {}
        for i, f in enumerate(batch):
            blob = data.get(f"f{i}")
            if blob and blob.get("text") and not blob.get("isTruncated"):
                texts[f.path] = blob["text"]
        return texts

    def last_commit_by(
        self, repo: Repo, commit: str, paths: list[str], user_node_id: str
    ) -> dict[str, datetime]:
        """When this user last committed to each path. Paths they never touched are left out."""
        dates: dict[str, datetime] = {}
        for start in range(0, len(paths), HISTORY_BATCH):
            batch = paths[start : start + HISTORY_BATCH]
            fields = " ".join(
                f"h{i}: history(first: 1, path: $p{i}, author: {{id: $user}}) "
                "{ nodes { committedDate } }"
                for i in range(len(batch))
            )
            declared = "".join(f", $p{i}: String!" for i in range(len(batch)))
            data = self._graphql(
                f"query($owner: String!, $name: String!, $head: GitObjectID!, $user: ID!{declared})"
                f" {{ repository(owner: $owner, name: $name) {{ object(oid: $head) "
                f"{{ ... on Commit {{ {fields} }} }} }} }}",
                {"owner": repo.owner, "name": repo.name, "head": commit, "user": user_node_id}
                | {f"p{i}": p for i, p in enumerate(batch)},
            )
            for i, path in enumerate(batch):
                nodes = (data.get("object") or {}).get(f"h{i}", {}).get("nodes", [])
                if nodes:
                    dates[path] = datetime.fromisoformat(nodes[0]["committedDate"])
        return dates
