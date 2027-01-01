"""Finds skill evidence in a user's public repos and decides what counts.

Evidence is accepted only if the repo is the user's own, the path is real project code, the
content matches (not just the filename), and the user committed to that file.
"""

import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from urllib.parse import quote

from .catalog import LANGUAGE_OF, Catalog
from .errors import AppError
from .evidence import EvidenceRow, clean_quote, evidence_id
from .github import GitHub, Repo, TreeFile

NOT_PROJECT_CODE = re.compile(
    r"(^|/)(node_modules|vendor|third_party|fixtures?|__fixtures__|cassettes|testdata|examples?|"
    r"samples?|templates?|docs?|dist|build|out|target|coverage|\.next|\.venv|venv|site-packages|"
    r"pods|\.dart_tool|generated|__snapshots__)/"
    r"|(^|/)(ios|macos|linux|windows)/(Runner(Tests)?|flutter)/"  # files Flutter generates
    r"|(^|/)MainActivity\.(java|kt)$"
    r"|\.min\.(js|css)$|\.d\.ts$|(^|/)(package-lock\.json|pnpm-lock\.yaml)$",
    re.IGNORECASE,
)
MANIFEST = re.compile(
    r"(^|/)(package\.json|requirements[^/]*\.txt|pyproject\.toml|pom\.xml|build\.gradle(\.kts)?)$"
)
PROSE = re.compile(r"\.(md|mdx|markdown|rst|txt|adoc|html?)$|(^|/)(README|CHANGELOG)[^/]*$", re.I)
COMMENT = re.compile(r"[ \t]*(//|/\*|\*|<!--|--[ \t]|#(?!include\b|\[|!))")
ENTRY_POINT = re.compile(
    r"(^|/)(main|index|app|server|db|database|config|client|cache|queue|api|model|train)\.\w+$",
    re.I,
)
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__)/|[._-](test|spec)\.\w+$|(^|/)test_", re.IGNORECASE)
MAX_BYTES = 200_000
MAX_NOTEBOOK_BYTES = 450_000
MIN_LANGUAGE_BYTES = 2_000
FILES_PER_RULE = 8
SOURCES_PER_REPO = 30
EXTRA_SOURCES = 40
CANDIDATES_PER_SKILL = 4
SEARCHED_FILES = 150
SEARCHED_CONFIG = 50
CONFIG_EXTS = {".yml", ".yaml", ".json", ".toml", ".tf", ".sh", ".sql", ".conf", ".ini", ""}
WORKERS = 16


@dataclass(frozen=True)
class Hit:
    skill_id: str
    path: str
    line: int
    quote: str
    is_import: bool


@dataclass
class RepoScan:
    repo: Repo
    commit: str | None = None
    files: list[TreeFile] = field(default_factory=list)
    evidence: list[EvidenceRow] = field(default_factory=list)
    packages: set[str] = field(default_factory=set)  # every dependency its manifests list
    texts: dict[str, str] = field(default_factory=dict)  # every file read so far, by path
    commits: dict[str, datetime | None] = field(default_factory=dict)  # user's last, by path
    failed: bool = False


def could_be_proof(path: str, line: str) -> bool:
    """Documents, dependency lists and comments mention skills without using them."""
    return not (PROSE.search(path) or MANIFEST.search(path) or COMMENT.match(line))


def is_project_code(path: str) -> bool:
    return not NOT_PROJECT_CODE.search(path)


def _extension(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def _hit(skill_id: str, path: str, text: str, m: re.Match[str], is_import: bool) -> Hit:
    start = m.start() + len(m.group(0)) - len(m.group(0).lstrip())
    line = text.count("\n", 0, start) + 1
    raw = text.splitlines()[line - 1]
    if path.endswith(".ipynb"):
        raw = raw.strip().strip('",').replace("\\n", "")
    return Hit(skill_id, path, line, clean_quote(raw), is_import)


def detect(path: str, text: str, catalog: Catalog) -> list[Hit]:
    """Every skill this one file gives evidence for, judged by its content."""
    hits = []
    ext = _extension(path)
    language = LANGUAGE_OF.get(ext)
    for skill in catalog.skills.values():
        if language and (pattern := skill.imports.get(language)) and (m := pattern.search(text)):
            hits.append(_hit(skill.id, path, text, m, True))
            continue
        for rule in skill.files:
            if rule.path.search(path) and (m := rule.content.search(text)):
                if rule.also and not rule.also.search(text):
                    continue
                hits.append(_hit(skill.id, path, text, m, False))
                break
        else:
            if ext in skill.extensions and (m := _first_code_line(ext, text)):
                hits.append(_hit(skill.id, path, text, m, False))
    return hits


def _first_code_line(ext: str, text: str) -> re.Match[str] | None:
    """A line that shows the language in use, such as a function or class definition."""
    keywords = (
        r"def|class|function|const|let|var|export|public|private|func|fun|interface|type|struct|"
        r"enum|void|int|double|auto|impl|pub|fn|async|abstract|final|import|from|package|#include"
    )
    prefix = r'^[ \t]*+"?[ \t]*+' if ext == ".ipynb" else r"^[ \t]*"
    strong = re.search(
        prefix + r"(export\s+|public\s+|async\s+|pub\s+|abstract\s+|final\s+|default\s+)*"
        r"(def|class|function|func|fn|interface|struct|enum|impl)\s+\w+.*$",
        text,
        re.MULTILINE,
    )
    return strong or re.search(rf"{prefix}({keywords})\b.*$", text, re.MULTILINE)


def declared_packages(path: str, text: str) -> dict[str, set[str]]:
    """Dependency names listed in a manifest, by ecosystem."""
    name = PurePosixPath(path).name
    if name == "package.json":
        try:
            data = json.loads(text)
        except ValueError:
            return {}
        groups = (
            (data.get("dependencies"), data.get("devDependencies"))
            if isinstance(data, dict)
            else ()
        )
        return {"npm": {k for g in groups if isinstance(g, dict) for k in g}}
    if name.endswith(".txt"):
        names = re.findall(r"^[ \t]*([A-Za-z0-9][\w.-]*)", text, re.MULTILINE)
        return {"pypi": {n.lower().replace("_", "-") for n in names}}
    if name == "pyproject.toml":
        quoted = re.findall(
            r"""["']([A-Za-z0-9][\w.-]*)[ \t]*+(?:\[[^\]\n]{0,100}\])?[ \t]*+[<>=~!;"']""", text
        )
        keys = re.findall(r"^([A-Za-z0-9][\w.-]*)\s*=\s*[\"'{]", text, re.MULTILINE)
        return {"pypi": {n.lower().replace("_", "-") for n in quoted + keys}}
    names = re.findall(r"<artifactId>\s*([\w.-]+)\s*</artifactId>", text)
    names += re.findall(r"""["'][\w.-]+:([\w.-]+)(?::[^"']*)?["']""", text)
    return {"maven": set(names)}


def _names_package(patterns: tuple[str, ...], declared: set[str]) -> str | None:
    for p in patterns:
        for name in sorted(declared):
            if name == p or (p.endswith("*") and name.startswith(p[:-1])):
                return name
    return None


class Scanner:
    def __init__(self, github: GitHub, catalog: Catalog):
        self.github = github
        self.catalog = catalog
        words = {w for s in catalog.skills.values() for w in (s.id, *s.aliases) if len(w) > 2}
        self._topic = re.compile("|".join(re.escape(w) for w in sorted(words)), re.IGNORECASE)
        self._source_exts = set(LANGUAGE_OF) | {
            e for s in catalog.skills.values() for e in s.extensions
        }

    def scan(
        self,
        repos: list[Repo],
        login: str,
        user_id: str,
        recheck: dict[str, list[EvidenceRow]] | None = None,
    ) -> list[RepoScan]:
        """Scan repos in parallel. A repo that cannot be read is marked failed, not empty."""

        def one(repo: Repo) -> RepoScan:
            try:
                return self._scan_repo(repo, login, user_id, (recheck or {}).get(repo.name, []))
            except AppError as exc:
                if exc.code != "github_unavailable":
                    raise
                return RepoScan(repo, failed=True)

        with ThreadPoolExecutor(WORKERS) as pool:
            return list(pool.map(one, repos))

    def _scan_repo(
        self, repo: Repo, login: str, user_id: str, recheck: list[EvidenceRow]
    ) -> RepoScan:
        commit = self.github.head(repo)
        if not commit:
            return RepoScan(repo)
        files = [f for f in self.github.tree(repo, commit) if is_project_code(f.path)]
        scan = RepoScan(repo, commit, files)
        by_path = {f.path: f for f in files}

        sources = self._rank_sources(files)
        first = {f.path: f for f in self._infrastructure(files)}
        first |= {f.path: f for f in sources[:SOURCES_PER_REPO]}
        first |= {r.path: by_path[r.path] for r in recheck if r.path in by_path}
        texts = scan.texts = self.github.contents(repo, list(first.values()))
        hits = [h for path, text in texts.items() for h in detect(path, text, self.catalog)]
        for path, text in texts.items():
            if MANIFEST.search(path):
                scan.packages |= {
                    n for names in declared_packages(path, text).values() for n in names
                }

        # A dependency with no import yet: look through more of the source before giving up.
        declared = self._declared(texts)
        unconfirmed = declared.keys() - {h.skill_id for h in hits}
        if unconfirmed and (rest := [f for f in sources if f.path not in texts][:EXTRA_SOURCES]):
            more = self.github.contents(repo, rest)
            texts |= more
            hits += [h for path, text in more.items() for h in detect(path, text, self.catalog)]

        scan.evidence = self._judge(scan, hits, declared, texts, recheck, login, user_id)
        return scan

    def read_more(self, scan: RepoScan, *, sources: bool) -> None:
        """Read config files the rules did not need, and more of the source if asked."""
        config = [
            f for f in scan.files if _extension(f.path) in CONFIG_EXTS and 0 < f.size <= MAX_BYTES
        ]
        wanted = config[:SEARCHED_CONFIG]
        if sources:
            wanted += self._rank_sources(scan.files)[:SEARCHED_FILES]
        missing = {f.path: f for f in wanted if f.path not in scan.texts}
        scan.texts |= self.github.contents(scan.repo, list(missing.values()))

    def read(self, scan: RepoScan, path: str) -> str | None:
        """One file's text. None if it is not in the repo, is binary or is too large."""
        if path not in scan.texts:
            target = [f for f in scan.files if f.path == path]
            scan.texts |= self.github.contents(scan.repo, target)
        return scan.texts.get(path)

    def authored(self, scan: RepoScan, paths: set[str], user_id: str) -> dict[str, datetime]:
        """When the user last committed to each path. Paths they never touched are left out."""
        if missing := sorted(paths - scan.commits.keys()):
            dates = self.github.last_commit_by(scan.repo, scan.commit or "", missing, user_id)
            scan.commits |= {p: dates.get(p) for p in missing}
        return {p: when for p in paths if (when := scan.commits[p])}

    def _infrastructure(self, files: list[TreeFile]) -> list[TreeFile]:
        def rank(f: TreeFile) -> tuple:
            return (not self._topic.search(f.path), f.path.count("/"), f.path)

        readable = [f for f in files if 0 < f.size <= MAX_BYTES]
        chosen = sorted((f for f in readable if MANIFEST.search(f.path)), key=rank)[:FILES_PER_RULE]
        for skill in self.catalog.skills.values():
            if skill.source_scan:
                continue
            for rule in skill.files:
                matches = sorted((f for f in readable if rule.path.search(f.path)), key=rank)
                chosen += matches[:FILES_PER_RULE]
        return chosen

    def _rank_sources(self, files: list[TreeFile]) -> list[TreeFile]:
        """Most telling files first, taking turns between languages."""
        groups: dict[str, list[TreeFile]] = defaultdict(list)
        for f in files:
            ext = _extension(f.path)
            limit = MAX_NOTEBOOK_BYTES if ext == ".ipynb" else MAX_BYTES
            if ext in self._source_exts and 100 <= f.size <= limit:
                groups[ext].append(f)
        for group in groups.values():
            group.sort(
                key=lambda f: (
                    bool(TEST_FILE.search(f.path)),  # tests show less than the code they test
                    not (self._topic.search(f.path) or ENTRY_POINT.search(f.path)),
                    -f.size,
                )
            )
        ordered = []
        for turn in range(max(map(len, groups.values()), default=0)):
            ordered += [g[turn] for g in groups.values() if turn < len(g)]
        return ordered

    def _declared(self, texts: dict[str, str]) -> dict[str, tuple[str, str]]:
        """Skill id to (manifest path, package name) for dependencies found in manifests."""
        found: dict[str, tuple[str, str]] = {}
        for path, text in texts.items():
            if not MANIFEST.search(path):
                continue
            for ecosystem, names in declared_packages(path, text).items():
                for skill in self.catalog.skills.values():
                    package = _names_package(skill.packages.get(ecosystem, ()), names)
                    if package:
                        found.setdefault(skill.id, (path, package))
        return found

    def _judge(
        self,
        scan: RepoScan,
        hits: list[Hit],
        declared: dict[str, tuple[str, str]],
        texts: dict[str, str],
        recheck: list[EvidenceRow],
        login: str,
        user_id: str,
    ) -> list[EvidenceRow]:
        sizes: dict[str, int] = defaultdict(int)
        for f in scan.files:
            sizes[_extension(f.path)] += f.size

        by_skill: dict[str, list[Hit]] = defaultdict(list)
        # Files that counted before go first, so a re-scan cannot lose them to a new ranking. Then
        # real code rather than its tests.
        known = {(r.skill_id, r.path) for r in recheck}
        for h in sorted(
            hits, key=lambda h: ((h.skill_id, h.path) not in known, bool(TEST_FILE.search(h.path)))
        ):
            skill = self.catalog.skills[h.skill_id]
            # A language needs more than a few lines in the repo.
            if skill.extensions and sum(sizes[e] for e in skill.extensions) < MIN_LANGUAGE_BYTES:
                continue
            by_skill[h.skill_id].append(h)
        candidates = {sid: found[:CANDIDATES_PER_SKILL] for sid, found in by_skill.items()}

        # Evidence the model found may have no rule behind it, so its quote is checked instead.
        still_there = [
            r
            for r in recheck
            if r.source == "model" and r.path in texts and contains(texts[r.path], r.quote)
        ]
        paths = {h.path for found in candidates.values() for h in found}
        paths |= {r.path for r in still_there if r.path}
        authored = self.authored(scan, paths, user_id)

        ci_ok: bool | None = None
        rows = []
        for skill_id, found in candidates.items():
            mine = next((h for h in found if h.path in authored), None)
            if not mine:
                rows.append(
                    self._row(
                        scan,
                        skill_id,
                        found[0].path,
                        found[0].line,
                        found[0].quote,
                        rejected=f"No commit to this file is linked to the GitHub account {login}.",
                    )
                )
                continue
            confirmed = mine.is_import
            if self.catalog.skills[skill_id].ci:
                if ci_ok is None:
                    ci_ok = self.github.ci_succeeded(scan.repo)
                confirmed = ci_ok
            rows.append(
                self._row(
                    scan,
                    skill_id,
                    mine.path,
                    mine.line,
                    mine.quote,
                    authored_at=authored[mine.path],
                    usage_confirmed=confirmed,
                )
            )
        for skill_id, (path, package) in declared.items():
            if skill_id not in by_skill:
                line, text = _find_line(texts[path], package)
                rows.append(
                    self._row(
                        scan,
                        skill_id,
                        path,
                        line,
                        text,
                        rejected="Listed as a dependency, but we found no code that uses it.",
                    )
                )
        proven = {r.skill_id for r in rows if r.accepted}
        for old in still_there:
            if old.path in authored and old.skill_id not in proven:
                line, _ = _find_line(texts[old.path], old.quote)
                rows.append(
                    self._row(
                        scan,
                        old.skill_id,
                        old.path,
                        line,
                        old.quote,
                        authored_at=authored[old.path],
                        source="model",
                    )
                )
        return rows

    def _row(
        self,
        scan: RepoScan,
        skill_id: str,
        path: str,
        line: int,
        text: str,
        *,
        rejected: str | None = None,
        source: str = "rule",
        **extra,
    ) -> EvidenceRow:
        repo = scan.repo
        url = f"https://github.com/{repo.owner}/{repo.name}/blob/{scan.commit}/{quote(path)}"
        if not path.endswith(".ipynb"):  # notebooks are rendered, so line links do nothing
            url += f"#L{line}"
        return EvidenceRow(
            id=evidence_id(skill_id, "repo_file", repo.name, path),
            skill_id=skill_id,
            kind="repo_file",
            label=f"{repo.name}: {path}",
            quote=text or path,
            accepted=rejected is None,
            rejected_reason=rejected,
            source=source,
            repo=repo.name,
            path=path,
            url=url,
            **extra,
        )

    def could_prove(self, skill_id: str, path: str, text: str) -> bool:
        """A skill in the catalog needs its rule to match. Others are judged line by line."""
        return skill_id not in self.catalog.skills or any(
            h.skill_id == skill_id for h in detect(path, text, self.catalog)
        )

    def check_proposal(
        self,
        scan: RepoScan,
        skill_id: str,
        skill_name: str,
        path: str,
        text: str,
        login: str,
        user_id: str,
    ) -> EvidenceRow | str:
        """Judge evidence the model proposed. Returns the evidence, or why it was refused."""
        if not any(f.path == path for f in scan.files):
            return "That file does not exist, or it is not project code."
        content = self.read(scan, path)
        if content is None:
            return "That file is binary or too large to check."
        known = self.catalog.skills.get(skill_id)
        if known:
            hit = next(
                (h for h in detect(path, content, self.catalog) if h.skill_id == skill_id), None
            )
            if not hit:
                return f"The file does not meet the rule for {skill_name}: {known.proves_when}."
            line, text = hit.line, hit.quote
        else:
            if PROSE.search(path) or MANIFEST.search(path):
                return "Documents and dependency lists are not proof. Find code that uses it."
            if len(text.strip()) < 8 or not contains(content, text):
                return "The quote is not in the file. Copy one full line exactly."
            if squash(skill_name) not in squash(text) + squash(path):
                return f"The quoted line does not mention {skill_name}."
            line, text = _find_line(content, text)
            if COMMENT.match(text):
                return "That line is a comment. Find code that uses it."
        authored = self.authored(scan, {path}, user_id)
        if path not in authored:
            return f"No commit to this file is linked to the GitHub account {login}."
        return self._row(
            scan,
            skill_id,
            path,
            line,
            clean_quote(text),
            authored_at=authored[path],
            source="model",
        )


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9+#]", "", text.lower())


def contains(text: str, fragment: str) -> bool:
    return " ".join(fragment.split()) in " ".join(text.split())


def _find_line(text: str, needle: str) -> tuple[int, str]:
    wanted = " ".join(needle.split())
    for number, line in enumerate(text.splitlines(), 1):
        if wanted in " ".join(line.split()):
            return number, clean_quote(line)
    return 1, clean_quote(needle)
