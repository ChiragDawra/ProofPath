"""Deep search: the model explores repos for evidence our rules missed.

The model chooses where to look. It cannot mark anything as proven: every file it proposes goes
through the same checks as a file our own rules found.
"""

from ..contracts import Skill
from ..errors import AppError, ModelUnavailable
from ..evidence import EvidenceRow
from ..llm import LLM, Guard, Tool, data
from ..scanner import RepoScan, Scanner

ROUNDS = 12
SECONDS = 75
MAX_SKILLS = 8
LISTED_FILES = 150
SHOWN_CHARS = 12_000
SYSTEM = (
    "You look for proof that a developer has used certain skills, by searching their public "
    "repositories. Be skeptical: a mention in a README, a comment or a dependency list is not "
    "proof. Look for code or configuration that uses the skill. Start with the repos most likely "
    "to contain it, list files, read the promising ones, then call propose_evidence. If a proposal "
    "is refused, read the reason before you try again. Stop when you have checked the likely "
    "places. Finding nothing is a good answer."
)


def _schema(**fields: str) -> dict:
    return {
        "type": "object",
        "properties": {k: {"type": "string", "description": v} for k, v in fields.items()},
        "required": list(fields),
    }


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

    def repo_scan(args: dict) -> RepoScan | None:
        return by_repo.get(str(args.get("repo", "")))

    def list_files(args: dict) -> dict:
        scan = repo_scan(args)
        if not scan:
            return {"error": "No such repo."}
        text = str(args.get("contains", "")).lower()
        paths = [f.path for f in scan.files if text in f.path.lower()]
        return {"files": paths[:LISTED_FILES], "total": len(paths)}

    def read_file(args: dict) -> dict:
        scan = repo_scan(args)
        target = next((f for f in scan.files if f.path == args.get("path")), None) if scan else None
        if not scan or not target:
            return {"error": "No such file."}
        text = scanner.github.contents(scan.repo, [target]).get(target.path)
        if text is None:
            return {"error": "That file is binary or too large."}
        return {"content": data(target.path, text[:SHOWN_CHARS]), "cut": len(text) > SHOWN_CHARS}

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

    repo, path = "Repository name from the list", "Full file path"
    tools = [
        Tool(
            "list_files",
            f"List a repo's files, at most {LISTED_FILES}.",
            _schema(repo=repo, contains="Only paths containing this text. Empty for all."),
            safe(list_files),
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
    skills = "\n".join(f"- {s.id}: {s.name}" for s in wanted.values())
    repos = "\n".join(
        f"- {s.repo.name} ({s.repo.language or 'unknown'}): {s.repo.description or ''}"[:200]
        for s in sorted(by_repo.values(), key=lambda s: s.repo.pushed_at, reverse=True)
    )
    try:
        llm.use_tools(
            SYSTEM,
            f"Skills still without proof:\n{skills}\n\n{data('repositories', repos)}",
            tools,
            guard,
            rounds=ROUNDS,
            seconds=SECONDS,
        )
    except (ModelUnavailable, AppError):
        if not found:  # otherwise keep what was already checked and accepted
            raise
    return list(found.values())
