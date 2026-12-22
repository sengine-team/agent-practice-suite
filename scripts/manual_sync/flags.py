"""Compare the options install.sh declares with the ones a page documents."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from scripts.manual_sync.model import Finding, compare_names

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.manual_sync.model import Manifest
    from scripts.manual_sync.page import PageInventory

HOST_MODES = frozenset({"auto", "all", "none"})
_HOST_ALT = re.compile(r"--host(?:=|\s+)((?:[A-Za-z0-9_-]+\|)+[A-Za-z0-9_<>-]+)")
_HOST_VALUE = re.compile(r"--host(?:\s+|=)([a-z][a-z0-9-]*(?:[,|][a-z][a-z0-9-]*)*)")
_HOST_WORD = r"auto|all|none|claude|codex|grok|agy"
_HOST_COMMA = re.compile(
    rf"(?:{_HOST_WORD})(?:\s*\([^)]*\))?(?:\s*,\s*(?:{_HOST_WORD})(?:\s*\([^)]*\))?)+",
)
_DELEGATE = re.compile(
    r"(?m)^exec\s+(?:bash|python3)\b[^\n]*scripts/(install(?:-main)?\.(?:bash|py))\b",
)
_LONG_FLAG = re.compile(r"--[a-z][a-z0-9-]*")
_CASE_OPTIONS = re.compile(
    r"(?m)^\s*((?:-[-\w]+(?:=\*)?|\w+)(?:\s*\|\s*(?:-[-\w]+(?:=\*)?|\w+))*)\)"
)
_COMMON_OPTIONS = {"--host", "--help"}


def host_tokens(text: str) -> frozenset[str]:
    """Return the values the installer accepts for --host."""
    match = _HOST_ALT.search(text)
    if match is not None:
        return frozenset(t for t in match.group(1).split("|") if "<" not in t and ">" not in t and t.casefold() != "csv" and t)
    found: set[str] = set()
    for listed in _HOST_COMMA.finditer(text):
        found.update(re.findall(rf"\b(?:{_HOST_WORD})\b", listed.group(0)))
    return frozenset(found)


def read_installer(repo: Path) -> str:
    """Read install.sh and its delegated installer, if present."""
    path = repo / "install.sh"
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    match = _DELEGATE.search(text)
    if match is None:
        return text
    delegated = repo / "scripts" / match.group(1)
    if not delegated.is_file():
        return text
    return text + "\n" + delegated.read_text(encoding="utf-8")


def installer_options(text: str) -> set[str]:
    """Return the long options an installer declares, except the common ones."""
    declarations = [
        *_CASE_OPTIONS.findall(text),
        *re.findall(r"(?im)^.*?usage:[^\n]*install\.sh([^\n]*)", text),
        *re.findall(r"""\.add_argument\(\s*((?:["']-[\w-]+["']\s*,?\s*)+)""", text),
        *re.findall(r"(?im)^[ \t]*# *(--[\w-]+(?: (?:and|or) --[\w-]+)*) (?:are|is) (?:names?|aliases?) for ", text),
    ]
    return {flag for decl in declarations for flag in _LONG_FLAG.findall(decl)} - _COMMON_OPTIONS


def _page_options(page: PageInventory, shipped: set[str]) -> frozenset[str]:
    if page.has_flag_list:
        return frozenset({f for s in page.flag_code for f in _LONG_FLAG.findall(s)} - _COMMON_OPTIONS)
    documented: set[str] = set()
    for snippet in page.code:
        if not snippet:
            continue
        flag = _LONG_FLAG.match(snippet.split(maxsplit=1)[0])
        if flag and (snippet in page.install_code or flag[0] in shipped):
            documented.add(flag[0])
        for line in snippet.splitlines():
            if (inv := re.match(r"(?:bash |sh )?(?:\./)?install\.sh\s+(.*)", line.strip())):
                documented.update(_LONG_FLAG.findall(inv[1]))
    return frozenset(documented - _COMMON_OPTIONS)


def _host_flags(names: frozenset[str]) -> frozenset[str]:
    return frozenset(f"--host={name}" for name in names)


def compare_flags(practice_id: str, manifest: Manifest, installer: str, page: PageInventory) -> list[Finding]:
    """Compare hosts and options in the installer, the manifest, and the page."""
    findings: list[Finding] = []
    tokens = host_tokens(installer)
    if tokens:
        findings.extend(compare_names(practice_id, "flag", _host_flags(tokens - HOST_MODES), _host_flags(manifest.hosts)))
    documented_hosts = frozenset(
        name
        for snippet in (page.flag_code if page.has_flag_list else page.install_code)
        for values in _HOST_VALUE.findall(snippet)
        for name in re.split(r"[,|]", values)
        if name not in {"value", "csv"}
    )
    findings.extend(compare_names(practice_id, "flag", frozenset(), _host_flags(documented_hosts - tokens)))
    shipped = installer_options(installer)
    findings.extend(compare_names(practice_id, "flag", frozenset(shipped), _page_options(page, shipped)))
    return findings
