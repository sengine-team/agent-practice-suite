"""Report every difference between the manual and the practice checkouts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from scripts.manual_sync.commands import command_groups, commands_with_help
from scripts.manual_sync.flags import compare_flags, installer_options, read_installer
from scripts.manual_sync.model import Finding, compare_names, load_manifest
from scripts.manual_sync.page import TOOL_NAV, PageInventory, read_page
from scripts.manual_sync.skills import shipped_skills

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.manual_sync.model import Practice

def _compare_nav(practice_id: str, page: PageInventory) -> list[Finding]:
    if not page.has_nav or page.nav_links == TOOL_NAV:
        return []
    expected = frozenset(f"{h} ({lbl})" for h, lbl in TOOL_NAV)
    actual = frozenset(f"{h} ({lbl})" for h, lbl in page.nav_links)
    return compare_names(practice_id, "nav", expected, actual) or [
        Finding("removed", "nav", practice_id, "order")
    ]


def _page_findings(suite_root: Path, practices: tuple[Practice, ...]) -> list[Finding]:
    tools = suite_root / "docs" / "tools"
    repo_ids = {p.practice_id for p in practices if p.repo is not None}
    findings = [
        Finding("missing", "page", pid, f"docs/tools/{pid}.html")
        for pid in sorted(repo_ids)
        if not (tools / f"{pid}.html").is_file()
    ]
    if tools.is_dir():
        findings.extend(Finding("removed", "page", p.stem, f"docs/tools/{p.name}") for p in sorted(tools.glob("*.html")) if p.stem not in repo_ids)
    return findings


def _flag_practice_findings(practice: Practice, practices: tuple[Practice, ...], repos_root: Path) -> list[Finding]:
    if practice.flag is None or practice.attaches_to is None:
        return []
    attached = next((i for i in practices if i.practice_id == practice.attaches_to), None)
    if attached is None or attached.repo is None:
        return [Finding("removed", "flag", practice.practice_id, practice.flag)]
    repo = repos_root / attached.repo
    if not repo.is_dir() or practice.flag in installer_options(read_installer(repo)):
        return []
    return [Finding("removed", "flag", practice.practice_id, practice.flag)]


def check_sync(suite_root: Path, repos_root: Path) -> tuple[Finding, ...]:
    """Compare the suite manual and manifest with practice checkouts."""
    manifest = load_manifest(suite_root, repos_root)
    findings = _page_findings(suite_root, manifest.practices)
    for practice in manifest.practices:
        findings.extend(_flag_practice_findings(practice, manifest.practices, repos_root))
        if practice.repo is None:
            continue
        repo = repos_root / practice.repo
        if not repo.is_dir():
            findings.append(Finding("missing", "checkout", practice.practice_id, practice.repo))
            continue
        page_path = suite_root / "docs" / "tools" / f"{practice.practice_id}.html"
        if not page_path.is_file():
            continue
        page, skills, commands = read_page(page_path), shipped_skills(repo), commands_with_help(repo)[0]
        documented_skills = page.skills if page.has_skill_list else skills & page.code
        findings.extend(compare_names(practice.practice_id, "skill", skills, documented_skills))
        documented_commands = page.commands if page.has_command_list else commands & page.code
        findings.extend(compare_names(practice.practice_id, "command", commands, documented_commands - command_groups(commands)))
        findings.extend(compare_flags(practice.practice_id, manifest, read_installer(repo), page))
        findings.extend(_compare_nav(practice.practice_id, page))
    unique = {item.line: item for item in findings}
    return tuple(unique[line] for line in sorted(unique))
