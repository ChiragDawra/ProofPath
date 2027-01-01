"""Deep search: the model explores repos for evidence our rules missed.

The model chooses where to look. It cannot mark anything as proven: every file it proposes goes
through the same checks as a file our own rules found.
"""

import logging
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from ..contracts import Skill
from ..errors import AppError, ModelUnavailable
from ..evidence import EvidenceRow
from ..llm import LLM, Guard, Tool, data
from ..scanner import WORKERS, RepoScan, Scanner, could_be_proof, squash

log = logging.getLogger(__name__)

ROUNDS = 4
SECONDS = 20
MAX_SKILLS = 8
LISTED_FILES = 150
SHOWN_CHARS = 12_000
SHOWN_MATCHES, MATCHES_PER_REPO, MATCH_CHARS = 20, 4, 200
LEADS, LEADS_PER_REPO, LEADS_CHECKED = 6, 2, 6
NO_REPO = "No such repo. Use only the name from the list, such as my-app."
SYSTEM = (
    "You look for proof that a developer has used certain skills, by searching their public "
    "repositories. Be skeptical: code must use the skill, not just mention it. A name inside a "
    "string, sample data or a list of skills is not use. You get only "
    f"{ROUNDS} turns, so call many tools at once in every turn. In your first turn, propose the "
    "best of the lines already found, if they show real use (the developer committed every one of "
    "those files), and search for every other skill "
    "with text that real use would contain, such as an import, a command or a config key. "
    "search_code looks through all repos at once. File names rarely name a skill. If a proposal "
    "is refused, read the reason before you try again. Stop when you have checked the likely "
    "places. Finding nothing is a good answer."
)


def _one_line_per_file(scan: RepoScan, skill: Skill, scanner: Scanner) -> dict[str, str]:
    """Path to the first line that names the skill, for a few files that could prove it."""
    found: dict[str, str] = {}
    for path, line in _usable_lines(scan, _mentions(skill.name)):
        if path not in found and scanner.could_prove(skill.id, path, scan.texts[path]):
            found[path] = line
        if len(found) == LEADS_CHECKED:
            break
    return found


def _schema(optional: tuple[str, ...] = (), **fields: str) -> dict:
    return {
        "type": "object",
        "properties": {k: {"type": "string", "description": v} for k, v in fields.items()},
        "required": [k for k in fields if k not in optional],
    }


def _mentions(skill_name: str) -> re.Pattern[str]:
    """Matches the name however code spells it: Argo CD, argo-cd or argocd."""
    words = re.findall(r"[a-z0-9+#]+", skill_name.lower())
    short = len("".join(words)) <= 3  # Git must not match inside "digit"
    edge = r"(?<![a-z0-9])" if short else ""
    return re.compile(edge + r"[^a-z0-9+#\n]?".join(map(re.escape, words)), re.IGNORECASE)


def _usable_lines(scan: RepoScan, pattern: re.Pattern[str]) -> Iterator[tuple[str, str]]:
    """Path and line of each match that could count as proof."""
    for path, text in list(scan.texts.items()):
        if not pattern.search(text):
            continue
        for line in text.splitlines():
            line = line.strip()
            if len(line) <= MATCH_CHARS and pattern.search(line) and could_be_proof(path, line):
                yield path, line


def _depends_on(scan: RepoScan, skill_name: str) -> bool:
    name = squash(skill_name)
    return len(name) > 2 and any(name in squash(p) for p in scan.packages)


def deep_search(
    llm: LLM,
    guard: Guard,
    scanner: Scanner,
    scans: list[RepoScan],
    unproven: list[Skill],
    login: str,
    user_id: str,
) -> list[EvidenceRow]:
    by_repo = {s.repo.name: s for s in scans if s.files}
    wanted = {s.id: s for s in unproven[:MAX_SKILLS]}
    found: dict[str, EvidenceRow] = {}
    locks = {name: Lock() for name in by_repo}

    def read_more(scan: RepoScan, *, sources: bool) -> None:
        with locks[scan.repo.name]:  # two searches of one repo must not download it twice
            scanner.read_more(scan, sources=sources)

    def prepare(scan: RepoScan) -> dict[str, list[tuple[str, str]]]:
        """Read more of a repo. Returns lines that name each skill, in files the user committed."""
        try:
            read_more(scan, sources=any(_depends_on(scan, s.name) for s in wanted.values()))
            lines = {s.id: _one_line_per_file(scan, s, scanner) for s in wanted.values()}
            paths = {path for found in lines.values() for path in found}
            authored = scanner.authored(scan, paths, user_id)
        except AppError as exc:  # the model can still search what the scan has read
            log.info("could not prepare a repo for search: %s", exc.code)
            return {}
        return {
            skill_id: [(p, line) for p, line in found.items() if p in authored][:LEADS_PER_REPO]
            for skill_id, found in lines.items()
        }

    def repo_scan(args: dict) -> RepoScan | None:
        return by_repo.get(str(args.get("repo", "")))

    def list_files(args: dict) -> dict:
        scan, text = repo_scan(args), str(args.get("contains", "")).lower()
        if args.get("repo") and not scan:
            return {"error": NO_REPO}
        files, total = {}, 0
        for s in [scan] if scan else by_repo.values():
            paths = [f.path for f in s.files if text in f.path.lower()]
            if shown := paths[: max(0, LISTED_FILES - total)]:
                files[s.repo.name] = shown
            total += len(paths)
        return {"files": files, "total": total}

    def search_code(args: dict) -> dict:
        scan, text = repo_scan(args), str(args.get("text", "")).strip()
        if args.get("repo") and not scan:
            return {"error": NO_REPO}
        if len(text) < 2:
            return {"error": "Give at least 2 characters to search for."}
        if scan:
            read_more(scan, sources=True)
        pattern, limit = re.compile(re.escape(text), re.IGNORECASE), MATCHES_PER_REPO
        if scan:
            limit = SHOWN_MATCHES
        matches, total = [], 0
        for s in [scan] if scan else by_repo.values():
            lines = list(_usable_lines(s, pattern))
            matches += [{"repo": s.repo.name, "path": p, "line": x} for p, x in lines[:limit]]
            total += len(lines)
        return {"matches": matches[:SHOWN_MATCHES], "total": total}

    def read_file(args: dict) -> dict:
        scan, path = repo_scan(args), str(args.get("path", ""))
        text = scanner.read(scan, path) if scan else None
        if text is None:
            return {"error": "No such file, or it is binary or too large."}
        return {"content": data(path, text[:SHOWN_CHARS]), "cut": len(text) > SHOWN_CHARS}

    def propose(args: dict) -> dict:
        scan, skill = repo_scan(args), wanted.get(str(args.get("skill_id", "")))
        if not scan or not skill:
            return {"accepted": False, "reason": "Unknown repo or skill_id."}
        result = scanner.check_proposal(
            scan,
            skill.id,
            skill.name,
            str(args.get("path", "")),
            str(args.get("quote", "")),
            login,
            user_id,
        )
        if isinstance(result, str):
            return {"accepted": False, "reason": result}
        found[result.id] = result
        return {"accepted": True}

    def safe(run):
        def wrapped(args: dict) -> dict:
            try:
                return run(args)
            except AppError as exc:  # GitHub trouble: tell the model and carry on
                return {"error": exc.message}

        return wrapped

    repo, path = "Repository name only, such as my-app", "Full file path"
    any_repo = f"{repo}. Leave out to cover every repo."
    tools = [
        Tool(
            "list_files",
            f"List file paths, at most {LISTED_FILES}.",
            _schema(("repo",), contains="Only paths containing this text", repo=any_repo),
            safe(list_files),
        ),
        Tool(
            "search_code",
            "Find lines of code and config that contain some text. Leaves out comments, documents "
            f"and dependency lists. Shows {SHOWN_MATCHES}.",
            _schema(
                ("repo",),
                text="Text to find. Upper and lower case are treated the same.",
                repo=any_repo,
            ),
            safe(search_code),
        ),
        Tool("read_file", "Read one file.", _schema(repo=repo, path=path), safe(read_file)),
        Tool(
            "propose_evidence",
            "Propose a file as proof of a skill. Code checks it and answers at once.",
            _schema(
                skill_id="Skill id from the list",
                repo=repo,
                path=path,
                quote="One full line from the file that shows the skill in use, copied exactly",
            ),
            safe(propose),
        ),
    ]

    def lead(skill: Skill) -> str:
        names = [s.repo.name for s in by_repo.values() if _depends_on(s, skill.name)]
        return f" | a dependency in: {', '.join(names)}" if names else ""

    with ThreadPoolExecutor(WORKERS) as pool:
        leads = dict(zip(by_repo, pool.map(prepare, by_repo.values()), strict=True))

    def lines_found(skill: Skill) -> list[str]:
        names = sorted(by_repo, key=lambda name: not _depends_on(by_repo[name], skill.name))
        return [
            f"- skill_id: {skill.id} | repo: {name} | path: {path} | line: {line}"
            for name in names
            for path, line in leads[name].get(skill.id, [])
        ][:LEADS]

    skills = "\n".join(f"- id: {s.id} | name: {s.name}{lead(s)}" for s in wanted.values())
    repos = "\n".join(
        f"- repo: {s.repo.name} | language: {s.repo.language or 'unknown'} | "
        f"about: {s.repo.description or ''}"[:200]
        for s in sorted(by_repo.values(), key=lambda s: s.repo.pushed_at, reverse=True)
    )
    lines = "\n".join(line for s in wanted.values() for line in lines_found(s)) or "None."
    try:
        llm.use_tools(
            SYSTEM,
            f"Skills still without proof:\n{skills}\n\n"
            f"{data('lines already found', lines)}\n\n{data('repositories', repos)}",
            tools,
            guard,
            rounds=ROUNDS,
            seconds=SECONDS,
        )
    except (ModelUnavailable, AppError):
        if not found:  # otherwise keep what was already checked and accepted
            raise
    return list(found.values())
