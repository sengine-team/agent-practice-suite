"""Rewrite the generated fragments of the practice pages."""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING

from scripts.manual_sync.commands import command_groups, commands_with_help
from scripts.manual_sync.flags import (
    HOST_MODES,
    host_tokens,
    installer_options,
    read_installer,
)
from scripts.manual_sync.model import load_manifest
from scripts.manual_sync.page import COMMAND_HEADING, SKILL_HEADING, TOOL_NAV
from scripts.manual_sync.skills import (
    format_sentence,
    shipped_skills,
    skill_descriptions,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from scripts.manual_sync.model import Manifest

_NAV_BLOCK = re.compile(r'(?m)^([ \t]*)<nav aria-label="Main">.*?</nav>', re.DOTALL)
_FLAGS_BLOCK = re.compile(r'(?m)^([ \t]*)<p data-sync="flags">.*?</p>', re.DOTALL)
_INSTALL_SECTION = re.compile(
    r"(?m)^([ \t]*)<h2>Install[^<]*</h2>.*?(?=^[ \t]*<h2>|^[ \t]*</article>|\Z)",
    re.DOTALL,
)
_DL_ENTRY = re.compile(
    r'(?m)^([ \t]*)<dt><code>([^<]+)</code></dt>\s*<dd>.*?</dd>[ \t]*\n?',
    re.DOTALL,
)


def _render_nav(indent: str) -> str:
    inner = f"{indent}  "
    links = "\n".join(f'{inner}<a href="{html.escape(h, quote=True)}">{html.escape(lbl)}</a>' for h, lbl in TOOL_NAV)
    return f'{indent}<nav aria-label="Main">\n{links}\n{indent}</nav>'


def _render_flags(manifest: Manifest, installer: str) -> str | None:
    tokens, options = host_tokens(installer), sorted(installer_options(installer))
    if not tokens and not options:
        return None
    parts: list[str] = []
    if tokens:
        hosts = [h for h in manifest.host_order if h in tokens]
        extras = sorted((tokens - HOST_MODES) - set(hosts))
        ordered = [
            *(["auto"] if "auto" in tokens else []),
            *(["all"] if "all" in tokens else []),
            *hosts, *extras,
            *(["none"] if "none" in tokens else []),
        ]
        suffix = "|&lt;csv&gt;" if (hosts or extras) else ""
        parts.append(f"<code>--host {'|'.join(ordered)}{suffix}</code>")
    parts.extend(f"<code>{html.escape(opt)}</code>" for opt in options)
    return f'<p data-sync="flags">Installer options: {", ".join(parts)}.</p>'


def _sync_flags(text: str, fragment: str | None) -> str:
    if fragment is None:
        return _FLAGS_BLOCK.sub("", text)
    if _FLAGS_BLOCK.search(text):
        return _FLAGS_BLOCK.sub(lambda m: f"{m.group(1)}{fragment}", text, count=1)
    if (match := _INSTALL_SECTION.search(text)) is None:
        return text
    block = match.group(0).rstrip("\n")
    return f"{text[:match.start()]}{block}\n{match.group(1)}{fragment}\n{text[match.end():]}"


def _dl_row(name: str, desc: str, indent: str, *, inline: bool) -> str:
    code_name, safe_desc = html.escape(name), html.escape(desc)
    if inline:
        return f"{indent}<dt><code>{code_name}</code></dt><dd>{safe_desc}</dd>\n"
    return f"{indent}<dt><code>{code_name}</code></dt>\n{indent}<dd>{safe_desc}</dd>\n"


def _sync_dl_section(text: str, heading: str, shipped: frozenset[str], descriptions: Mapping[str, str], prefix: str) -> str:
    marker = f"<h3>{heading}</h3>"
    if (start := text.find(marker)) < 0:
        return text
    body_start = start + len(marker)
    end_re = r'(?m)^[ \t]*(?:<h[23]\b|</article>|<p>\s*<a href="\.\./guides/install\.html")'
    end_match = re.search(end_re, text[body_start:])
    end = body_start + end_match.start() if end_match else len(text)
    kept: set[str] = set()
    groups = command_groups(shipped)
    entry_indent, inline_dd = "        ", True

    def _keep_or_drop(match: re.Match[str]) -> str:
        nonlocal entry_indent, inline_dd
        entry_indent = match.group(1)
        inline_dd = "\n" not in match.group(0).rstrip("\n")
        name = " ".join(html.unescape(match.group(2)).split())
        if name in shipped or name in groups:
            kept.add(name)
            return match.group(0)
        return ""

    updated = _DL_ENTRY.sub(_keep_or_drop, text[body_start:end])
    missing = sorted(shipped - kept)
    if missing and (close_idx := updated.rfind("</dl>")) >= 0:
        rows = "".join(
            _dl_row(n, format_sentence(descriptions.get(n, ""), f"{prefix} {n}."), entry_indent, inline=inline_dd) for n in missing
        )
        line_start = updated.rfind("\n", 0, close_idx) + 1
        insert_at = line_start if updated[line_start:close_idx].strip() == "" else close_idx
        updated = updated[:insert_at] + rows + updated[insert_at:]
    return text[:body_start] + updated + text[end:]


def sync_manual(suite_root: Path, repos_root: Path) -> tuple[Path, ...]:
    """Deterministically sync nav, flags, skills, and commands in docs/tools/*.html."""
    manifest = load_manifest(suite_root, repos_root)
    changed: list[Path] = []
    for practice in manifest.practices:
        if practice.repo is None:
            continue
        repo = repos_root / practice.repo
        page_path = suite_root / "docs" / "tools" / f"{practice.practice_id}.html"
        if not repo.is_dir() or not page_path.is_file():
            continue
        original = page_path.read_text(encoding="utf-8")
        updated = _NAV_BLOCK.sub(lambda m: _render_nav(m.group(1)), original, count=1)
        updated = _sync_flags(updated, _render_flags(manifest, read_installer(repo)))
        updated = _sync_dl_section(updated, SKILL_HEADING, shipped_skills(repo), skill_descriptions(repo), "Use")
        commands, cmd_help = commands_with_help(repo)
        updated = _sync_dl_section(updated, COMMAND_HEADING, commands, cmd_help, "Run")
        if updated != original:
            _ = page_path.write_text(updated, encoding="utf-8")
            changed.append(page_path)
    return tuple(sorted(changed))
