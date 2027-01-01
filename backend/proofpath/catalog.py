"""The skill catalog: names, detection rules, resources and templates."""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from .contracts import Resource

CATALOG_DIR = Path(__file__).parent.parent / "catalog"
LANGUAGE_OF = {
    **dict.fromkeys((".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"), "js"),
    **dict.fromkeys((".py", ".ipynb"), "py"),
    ".java": "java",
    ".dart": "dart",
}
# A name must not touch letters, digits, + or #, so "Java" does not match "JavaScript".
LEFT, RIGHT = r"(?<![A-Za-z0-9+#])", r"(?![A-Za-z0-9+#])"


@dataclass(frozen=True)
class FileRule:
    path: re.Pattern[str]
    content: re.Pattern[str]
    also: re.Pattern[str] | None


@dataclass(frozen=True)
class SkillDef:
    id: str
    name: str
    hours: int
    needs: tuple[str, ...]
    concepts: tuple[str, ...]
    goals: tuple[str, ...]
    build_task: str
    proves_when: str
    resources: tuple[Resource, ...]
    easier: Resource
    aliases: tuple[str, ...]
    exact: tuple[str, ...]
    files: tuple[FileRule, ...] = ()
    packages: dict[str, tuple[str, ...]] = field(default_factory=dict)
    imports: dict[str, re.Pattern[str]] = field(default_factory=dict)
    extensions: tuple[str, ...] = ()
    ci: bool = False
    source_scan: bool = False


def _line_start(pattern: str) -> str:
    """Keep leading whitespace on one line. See _import_pattern for why."""
    return pattern.replace(r"^\s*", r"^[ \t]*")


def _import_pattern(language: str, modules: list[str]) -> re.Pattern[str]:
    names = "|".join(
        re.escape(m.rstrip("*")) + (r"[\w./:-]*" if m.endswith("*") else "") for m in modules
    )
    # [ \t] and not \s at line starts: \s also matches newlines, which makes a file of blank lines
    # take quadratic time.
    # Notebook lines look like `    "import pandas as pd\n",`, hence the optional quote.
    return re.compile(
        {
            "js": rf"""(?:\bfrom\s*|\brequire\(\s*|^[ \t]*import\s+|\bimport\(\s*)"""
            rf"""["'](?:{names})(?:/[^"']*)?["']""",
            "py": rf'^[ \t]*+"?[ \t]*+(?:from\s+(?:{names})(?:\.[\w.]+)?\s+import\b|'
            rf"import[ \t]+(?:[\w.]+(?:[ \t]+as[ \t]+\w+)?[ \t]*,[ \t]*)*(?:{names})\b)",
            "java": rf"^[ \t]*import\s+(?:static\s+)?(?:{names})[.;]",
            "dart": rf"""^[ \t]*import\s+["'](?:{names})""",
        }[language],
        re.MULTILINE,
    )


def _build(raw: dict) -> SkillDef:
    packages = {eco: tuple(names) for eco, names in raw.get("packages", {}).items()}
    modules: dict[str, list[str]] = {k: list(v) for k, v in raw.get("modules", {}).items()}
    if "npm" in packages:
        modules["js"] = [*packages["npm"], *modules.get("js", [])]
    if "pypi" in packages and "py" not in modules:
        modules["py"] = [p.replace("-", "_") for p in packages["pypi"]]
    return SkillDef(
        id=raw["id"],
        name=raw["name"],
        hours=raw["hours"],
        needs=tuple(raw["needs"]),
        concepts=tuple(raw["concepts"]),
        goals=tuple(raw["goals"]),
        build_task=raw["build_task"],
        proves_when=raw["proves_when"],
        resources=tuple(Resource(**r) for r in raw["resources"]),
        easier=Resource(**raw["easier"]),
        aliases=tuple(raw.get("aliases", [])),
        exact=tuple(raw.get("exact", [])),
        files=tuple(
            FileRule(
                re.compile(f["path"], re.IGNORECASE),
                re.compile(_line_start(f["content"]), re.MULTILINE | re.IGNORECASE),
                re.compile(_line_start(f["also"]), re.MULTILINE) if "also" in f else None,
            )
            for f in raw.get("files", [])
        ),
        packages=packages,
        imports={lang: _import_pattern(lang, names) for lang, names in modules.items()},
        extensions=tuple(raw.get("extensions", [])),
        ci=raw.get("ci", False),
        source_scan=raw.get("source_scan", False),
    )


@dataclass(frozen=True)
class RolePreset:
    title: str
    description: str


class Catalog:
    def __init__(self, skills: list[SkillDef], ignore: list[str], roles: dict[str, RolePreset]):
        self.skills = {s.id: s for s in skills}
        self.roles = roles
        names: dict[str, str] = {}
        exact: dict[str, str] = {}
        for s in skills:
            for alias in s.aliases:
                names[alias.lower()] = s.id
            for alias in s.exact:
                exact[alias] = s.id
        self._ignore_re = re.compile(LEFT + "(?:" + "|".join(ignore) + ")", re.IGNORECASE)
        self._names, self._exact = names, exact
        self._names_re = self._alternation(names, re.IGNORECASE)
        self._exact_re = self._alternation(exact, 0)

    @staticmethod
    def _alternation(names: dict[str, str], flags: int) -> re.Pattern[str]:
        # Longest first, so "Docker Compose" wins over "Docker".
        ordered = sorted(names, key=len, reverse=True)
        return re.compile(LEFT + "(" + "|".join(map(re.escape, ordered)) + ")" + RIGHT, flags)

    def find_skills(self, text: str) -> list[str]:
        """Skill ids named in the text, one entry per mention."""
        found: list[str] = []

        def take(m: re.Match[str]) -> str:
            found.append(self._names[m.group(1).lower()])
            return " " * len(m.group(0))

        text = self._ignore_re.sub(lambda m: " " * len(m.group(0)), text)
        rest = self._names_re.sub(take, text)
        found += [self._exact[m.group(1)] for m in self._exact_re.finditer(rest)]
        return found

    def match_name(self, name: str) -> str | None:
        """The skill a short name refers to, if the whole name is one we know."""
        clean = name.strip()
        for s in self.skills.values():
            if s.name.lower() == clean.lower():
                return s.id
        return self._names.get(clean.lower()) or self._exact.get(clean)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]


@lru_cache
def get_catalog() -> Catalog:
    raw = yaml.safe_load((CATALOG_DIR / "skills.yaml").read_text())
    roles = yaml.safe_load((CATALOG_DIR / "roles.yaml").read_text())
    return Catalog(
        [_build(s) for s in raw["skills"]],
        raw["ignore"],
        {key: RolePreset(**value) for key, value in roles.items()},
    )
