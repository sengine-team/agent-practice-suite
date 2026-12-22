"""Read the skills a checkout ships and their one-sentence descriptions."""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_SKILL_GLOBS = (
    "skills/*/SKILL.md",
    "plugin/skills/*/SKILL.md",
    "marketplace/plugins/*/skills/*/SKILL.md",
)


def _skill_files(repo: Path) -> list[Path]:
    return [
        path
        for pattern in _SKILL_GLOBS
        for path in repo.glob(pattern)
        if not any(part.startswith(".") for part in path.relative_to(repo).parts)
    ]


def shipped_skills(repo: Path) -> frozenset[str]:
    """Return the names of the skills in a checkout."""
    return frozenset(path.parent.name for path in _skill_files(repo))


def skill_descriptions(repo: Path) -> dict[str, str]:
    """Return each skill's description as one sentence."""
    return {path.parent.name: _skill_desc(path, path.parent.name) for path in _skill_files(repo)}


def format_sentence(raw: str, fallback: str) -> str:
    """Return the first sentence of raw, capitalized, or the fallback when empty."""
    text = " ".join(raw.strip().strip("\"'").split())
    first = text.split(". ", maxsplit=1)[0].rstrip(".") if text else ""
    return f"{first[0].upper()}{first[1:]}." if first else fallback


def _skill_desc(path: Path, name: str) -> str:
    fallback = f"Use the {name} skill."
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return fallback
    front = list(itertools.takewhile(lambda line: line.strip() != "---", lines[1:]))
    for index, line in enumerate(front):
        if line.startswith("description:"):
            rest = line.partition(":")[2].strip()
            if rest not in {">", "|", ">-", "|-"}:
                return format_sentence(rest, fallback)
            block = itertools.takewhile(lambda ln: ln.startswith((" ", "\t")), front[index + 1:])
            return format_sentence(" ".join(ln.strip() for ln in block), fallback)
    return fallback
