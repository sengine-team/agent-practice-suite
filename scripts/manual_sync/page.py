"""Collect skills, commands, flags, and nav links from one practice page."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from pathlib import Path

SKILL_HEADING = "Skills you can ask your agent to use"
COMMAND_HEADING = "Command reference"
TOOL_NAV: tuple[tuple[str, str], ...] = (
    ("../index.html#directory", "Directory"),
    ("../index.html#workflow", "Import example"),
    ("../guides/install.html", "Install"),
    ("../guides/apply-to-repo.html", "Adoption"),
    ("../guides/standalone-vs-ops.html", "Standalone or Ops"),
    ("../guides/ops-and-garden.html", "Ops and Garden"),
    ("../guides/workflows.html", "Workflows"),
)


@dataclass(frozen=True)
class PageInventory:
    """Skills, commands, flags, and nav collected from one manual page."""

    skills: frozenset[str]
    commands: frozenset[str]
    install_text: str
    code: frozenset[str] = frozenset()
    install_code: frozenset[str] = frozenset()
    flag_code: frozenset[str] = frozenset()
    nav_links: tuple[tuple[str, str], ...] = ()
    has_skill_list: bool = False
    has_command_list: bool = False
    has_flag_list: bool = False
    has_nav: bool = False


class _PageParser(HTMLParser):
    """Collect inventory sections and nav links from one practice page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skills: set[str] = set()
        self.commands: set[str] = set()
        self._install: list[str] = []
        self._code: set[str] = set()
        self._install_code: set[str] = set()
        self._flag_code: set[str] = set()
        self._nav_links: list[tuple[str, str]] = []
        self._has_skill_list = self._has_command_list = False
        self._has_flag_list = self._has_nav = False
        self._in_flag_sync = self._in_nav = self._in_dt = self._in_code = False
        self._nav_href: str | None = None
        self._nav_text: list[str] = []
        self._capture = self._heading = ""
        self._heading_text: list[str] = []
        self._code_text: list[str] = []

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"h2", "h3"}:
            self._heading, self._heading_text = tag, []
        elif tag == "dt":
            self._in_dt = True
        elif tag == "code":
            self._in_code, self._code_text = True, []
        elif tag == "p" and ("data-sync", "flags") in attrs:
            self._in_flag_sync = self._has_flag_list = True
        elif tag == "nav" and ("aria-label", "Main") in attrs:
            self._in_nav = self._has_nav = True
        elif tag == "a" and self._in_nav:
            self._nav_href, self._nav_text = dict(attrs).get("href") or "", []

    def _finish_code(self) -> None:
        snippet = "".join(self._code_text).strip()
        text = " ".join(snippet.split())
        self._code.add(snippet)
        if self._capture == "install":
            self._install_code.add(snippet)
        if self._in_flag_sync:
            self._flag_code.add(snippet)
        if text and self._in_dt:
            if self._capture == "skill":
                self.skills.add(text)
            elif self._capture == "command":
                self.commands.add(text)
        self._in_code = False

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag == self._heading and tag in {"h2", "h3"}:
            self._finish_heading(tag, "".join(self._heading_text).strip())
            self._heading = ""
        elif tag == "code" and self._in_code:
            self._finish_code()
        elif tag == "dt":
            self._in_dt = False
        elif tag == "p" and self._in_flag_sync:
            self._in_flag_sync = False
        elif tag == "nav" and self._in_nav:
            self._in_nav = False
        elif tag == "a" and self._nav_href is not None:
            self._nav_links.append((self._nav_href, " ".join("".join(self._nav_text).split())))
            self._nav_href = None

    @override
    def handle_data(self, data: str) -> None:
        if self._heading:
            self._heading_text.append(data)
        elif self._in_code:
            self._code_text.append(data)
        elif self._nav_href is not None:
            self._nav_text.append(data)
        if self._capture == "install" and not self._heading:
            self._install.append(data)

    def _finish_heading(self, tag: str, title: str) -> None:
        if tag == "h2":
            self._capture = "install" if title.startswith("Install") else ""
        elif title == SKILL_HEADING:
            self._has_skill_list, self._capture = True, "skill"
        elif title == COMMAND_HEADING:
            self._has_command_list, self._capture = True, "command"
        elif self._capture in {"skill", "command"}:
            self._capture = ""

    def inventory(self) -> PageInventory:
        """Return the sections collected from the page."""
        return PageInventory(
            frozenset(self.skills),
            frozenset(self.commands),
            "".join(self._install),
            frozenset(self._code),
            frozenset(self._install_code),
            frozenset(self._flag_code),
            tuple(self._nav_links),
            self._has_skill_list,
            self._has_command_list,
            self._has_flag_list,
            self._has_nav,
        )


def read_page(path: Path) -> PageInventory:
    """Return the inventory of one practice page."""
    parser = _PageParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser.inventory()
