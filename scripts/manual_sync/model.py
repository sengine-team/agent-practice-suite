"""Read suite-manifest.json and describe a mismatch between two inventories."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


class CheckError(Exception):
    """The suite or the repos root cannot be checked."""


@dataclass(frozen=True)
class Finding:
    """One deterministic inventory mismatch."""

    kind: Literal["missing", "removed"]
    subject: str
    practice: str
    name: str

    @property
    def line(self) -> str:
        """Render the stable report line."""
        return f"{self.kind} {self.subject} {self.practice} {self.name}"


@dataclass(frozen=True)
class Practice:
    """One manifest practice the checker knows how to compare."""

    practice_id: str
    repo: str | None
    flag: str | None
    attaches_to: str | None


@dataclass(frozen=True)
class Manifest:
    """The host list and practices from suite-manifest.json."""

    hosts: frozenset[str]
    practices: tuple[Practice, ...]
    host_order: tuple[str, ...] = ()


def compare_names(practice: str, subject: str, shipped: frozenset[str], documented: frozenset[str]) -> list[Finding]:
    """Report names that only one of two inventories has."""
    return [
        *(Finding("missing", subject, practice, n) for n in sorted(shipped - documented)),
        *(Finding("removed", subject, practice, n) for n in sorted(documented - shipped)),
    ]


def default_repos_root(suite_root: Path) -> Path:
    """Return the parent of the agent-practice-suite checkout that holds this suite."""
    for candidate in (suite_root, *suite_root.parents):
        if candidate.name == "agent-practice-suite":
            return candidate.parent
    return suite_root.parent


def load_manifest(suite_root: Path, repos_root: Path) -> Manifest:
    """Read the manifest and require at least one of its checkouts under repos_root."""
    path = suite_root / "suite-manifest.json"
    if not path.is_file():
        raise CheckError(f"missing {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CheckError(f"invalid suite-manifest.json: {exc}") from exc
    if not isinstance(raw, dict):
        raise CheckError("suite-manifest.json must be an object")
    hosts_raw, practices_raw = raw.get("hosts"), raw.get("practices")
    if not isinstance(hosts_raw, list) or not all(isinstance(h, str) for h in hosts_raw):
        raise CheckError("suite-manifest.json hosts must be a list of strings")
    if not isinstance(practices_raw, dict):
        raise CheckError("suite-manifest.json practices must be an object")
    practices = sorted((_read_practice(k, v) for k, v in practices_raw.items()), key=lambda item: item.practice_id)
    if not any(item.repo is not None and (repos_root / item.repo).is_dir() for item in practices):
        raise CheckError(f"no sibling checkouts under {repos_root}")
    return Manifest(frozenset(hosts_raw), tuple(practices), tuple(hosts_raw))


def _read_practice(practice_id: str, body: object) -> Practice:
    if Path(practice_id).name != practice_id or practice_id in {"", ".", ".."}:
        raise CheckError(f"invalid practice id {practice_id!r}")
    if not isinstance(body, dict):
        raise CheckError(f"practice {practice_id} must be an object")
    repo = body.get("repo")
    if isinstance(repo, str) and repo:
        if Path(repo).name != repo or repo in {".", ".."}:
            raise CheckError(f"practice {practice_id} needs a sibling repository name")
        return Practice(practice_id, repo, None, None)
    flag, attaches = body.get("flag"), body.get("attaches_to")
    if repo is None and isinstance(flag, str) and flag and isinstance(attaches, str) and attaches:
        return Practice(practice_id, None, flag, attaches)
    raise CheckError(f"practice {practice_id} needs a repo or an attached flag")
