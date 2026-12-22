#!/usr/bin/env python3
"""Compare practice manuals and suite-manifest.json with sibling checkouts.

The checker reads suite-manifest.json, each practice page under docs/tools, and
the sibling repository named by that practice. It reports skills, commands, and
install.sh host flags that one side has and the other does not. Output lines
are sorted and contain no timestamps.
"""

from __future__ import annotations

import argparse
import ast
import html
import itertools
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Literal, override

if TYPE_CHECKING:
    from collections.abc import Mapping

_SKILL_GLOBS = (
    "skills/*/SKILL.md",
    "plugin/skills/*/SKILL.md",
    "marketplace/plugins/*/skills/*/SKILL.md",
)
_SCAN_ROOTS = ("src", "scripts", "plugin/scripts")
_HOST_MODES = frozenset({"auto", "all", "none"})
_HOST_ALT = re.compile(r"--host(?:=|\s+)((?:[A-Za-z0-9_-]+\|)+[A-Za-z0-9_<>-]+)")
_HOST_VALUE = re.compile(r"--host(?:\s+|=)([a-z][a-z0-9-]*(?:[,|][a-z][a-z0-9-]*)*)")
_HOST_WORD = r"auto|all|none|claude|codex|grok|agy"
_HOST_COMMA = re.compile(
    rf"(?:{_HOST_WORD})(?:\s*\([^)]*\))?(?:\s*,\s*(?:{_HOST_WORD})(?:\s*\([^)]*\))?)+",
)
_DELEGATE = re.compile(
    r"(?m)^exec\s+(?:bash|python3)\b[^\n]*scripts/(install(?:-main)?\.(?:bash|py))\b",
)
_SKILL_HEADING = "Skills you can ask your agent to use"
_COMMAND_HEADING = "Command reference"
_TOOL_NAV: tuple[tuple[str, str], ...] = (
    ("../index.html#directory", "Directory"),
    ("../index.html#workflow", "Import example"),
    ("../guides/install.html", "Install"),
    ("../guides/apply-to-repo.html", "Adoption"),
    ("../guides/standalone-vs-ops.html", "Standalone or Ops"),
    ("../guides/ops-and-garden.html", "Ops and Garden"),
    ("../guides/workflows.html", "Workflows"),
)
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


@dataclass(frozen=True)
class Parser:
    """An argparse parser or subparsers object and its command path."""

    kind: Literal["parser", "subparsers"]
    path: str


@dataclass(frozen=True)
class Words:
    """String literals bound by a for-loop or helper call."""

    values: tuple[str, ...]


@dataclass(frozen=True)
class LocalFunc:
    """A nested helper function capturing its enclosing parser environment."""

    node: ast.FunctionDef
    env: dict[str, EnvValue]
    module: ModuleInfo


@dataclass(frozen=True)
class Bound:
    """A bound argparse method on a parser or subparsers object."""

    parser: Parser
    method: Literal["add_parser", "add_subparsers"]


type EnvValue = Parser | Words | LocalFunc | Bound


@dataclass
class ModuleInfo:
    """Parsed Python module and the imports the command walk needs."""

    path: Path
    rel: str
    tree: ast.Module
    functions: dict[str, ast.FunctionDef]
    import_functions: dict[str, tuple[str, str]]
    import_modules: dict[str, str]
    parser_names: frozenset[str]
    typer_names: set[str]
    import_typers: dict[str, tuple[str, str]]


def default_repos_root(suite_root: Path) -> Path:
    """Return the parent of the agent-practice-suite checkout that holds this suite."""
    for candidate in (suite_root, *suite_root.parents):
        if candidate.name == "agent-practice-suite":
            return candidate.parent
    return suite_root.parent


def _load_manifest(suite_root: Path) -> Manifest:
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
        elif title == _SKILL_HEADING:
            self._has_skill_list, self._capture = True, "skill"
        elif title == _COMMAND_HEADING:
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


def _read_page(path: Path) -> PageInventory:
    parser = _PageParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser.inventory()


def _shipped_skills(repo: Path) -> frozenset[str]:
    names: set[str] = set()
    for pattern in _SKILL_GLOBS:
        for path in repo.glob(pattern):
            parts = path.relative_to(repo).parts
            if any(part.startswith(".") for part in parts):
                continue
            names.add(path.parent.name)
    return frozenset(names)


def _host_tokens(text: str) -> frozenset[str]:
    match = _HOST_ALT.search(text)
    if match is not None:
        return frozenset(t for t in match.group(1).split("|") if "<" not in t and ">" not in t and t.casefold() != "csv" and t)
    found: set[str] = set()
    for listed in _HOST_COMMA.finditer(text):
        found.update(re.findall(rf"\b(?:{_HOST_WORD})\b", listed.group(0)))
    return frozenset(found)


def _read_installer(repo: Path) -> str:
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


def _join_command(parent: str, name: str) -> str:
    if parent == "":
        return name
    return f"{parent} {name}"


def _rel_matches(rel: str, suffix: str) -> bool:
    return rel == suffix or rel.endswith("/" + suffix)


def _literal_rows(node: ast.expr) -> tuple[tuple[str, ...], ...] | None:
    if not isinstance(node, ast.Tuple | ast.List):
        return None
    rows: list[tuple[str, ...]] = []
    for item in node.elts:
        if isinstance(item, ast.Constant) and isinstance(item.value, str):
            rows.append((item.value,))
            continue
        if isinstance(item, ast.Tuple | ast.List) and item.elts:
            first = item.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                rows.append((first.value,))
                continue
        return None
    return tuple(rows)


def _is_parser_ctor(call: ast.Call, custom_names: frozenset[str]) -> bool:
    func = call.func
    named = isinstance(func, ast.Name) and (func.id == "ArgumentParser" or func.id in custom_names)
    return named or (isinstance(func, ast.Attribute) and func.attr == "ArgumentParser")


def _custom_parser_names(tree: ast.Module) -> frozenset[str]:
    """Return local classes that inherit from argparse.ArgumentParser."""
    names = {"ArgumentParser"}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        if any(
            (isinstance(base, ast.Name) and base.id in names)
            or (isinstance(base, ast.Attribute) and base.attr == "ArgumentParser")
            for base in node.bases
        ):
            names.add(node.name)
    names.remove("ArgumentParser")
    return frozenset(names)


def _python_files(repo: Path) -> list[Path]:
    found: list[Path] = []
    for root_name in _SCAN_ROOTS:
        root = repo / root_name
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            parts = path.relative_to(repo).parts
            if any(part.startswith(".") or part in {"tests", "dist", "mutants"} for part in parts):
                continue
            found.append(path)
    return sorted(found)


def _parse_modules(repo: Path) -> dict[str, ModuleInfo]:
    modules: dict[str, ModuleInfo] = {}
    for path in _python_files(repo):
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise CheckError(f"cannot read Python source {path}: {exc}") from exc
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            raise CheckError(f"invalid Python source {path}: {exc.msg}") from exc
        rel = path.relative_to(repo).as_posix()
        funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        modules[rel] = ModuleInfo(path, rel, tree, funcs, {}, {}, _custom_parser_names(tree), _assigned_typer_names(tree), {})
    _bind_imports(modules)
    return modules


def _assigned_typer_names(tree: ast.Module) -> set[str]:
    return {
        node.targets[0].id
        for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Call)
        and _is_typer_ctor(node.value)
    }


def _module_for_dotted(modules: dict[str, ModuleInfo], dotted: str) -> ModuleInfo | None:
    base = dotted.replace(".", "/")
    found = [
        info for info in modules.values()
        if _rel_matches(info.rel, f"{base}.py") or _rel_matches(info.rel, f"{base}/__init__.py")
    ]
    return min(found, key=lambda info: len(info.rel)) if found else None


def _module_for_rel(modules: dict[str, ModuleInfo], rel: str) -> ModuleInfo | None:
    if (direct := modules.get(rel)) is not None:
        return direct
    if rel.endswith(".py") and (init := modules.get(rel[:-3] + "/__init__.py")) is not None:
        return init
    found = [info for info in modules.values() if _rel_matches(info.rel, rel)]
    return min(found, key=lambda info: len(info.rel)) if found else None


def _relative_suffix(current_rel: str, level: int, module: str | None) -> str | None:
    parts = current_rel.split("/")[:-1]
    up = level - 1
    if up > len(parts):
        return None
    if up:
        parts = parts[:-up]
    if module is not None:
        parts.extend(module.split("."))
    return "/".join(parts) + ".py" if parts else None


def _bind_imports(modules: dict[str, ModuleInfo]) -> None:
    for info in modules.values():
        for node in info.tree.body:
            if isinstance(node, ast.Import):
                _bind_import(modules, info, node)
            elif isinstance(node, ast.ImportFrom):
                _bind_import_from(modules, info, node)
    _follow_reexports(modules)


def _follow_reexports(modules: dict[str, ModuleInfo]) -> None:
    """Copy imported names that an earlier module had not bound yet."""
    for _ in range(len(modules)):
        changed = False
        for info in modules.values():
            for node in info.tree.body:
                if isinstance(node, ast.ImportFrom):
                    changed = _copy_reexport(modules, info, node) or changed
        if not changed:
            return


def _copy_reexport(modules: dict[str, ModuleInfo], info: ModuleInfo, node: ast.ImportFrom) -> bool:
    target = _import_from_target(modules, info.rel, node)
    if target is None:
        return False
    changed = False
    for alias in node.names:
        local = alias.asname or alias.name
        if local not in info.import_typers and (bound := target.import_typers.get(alias.name)):
            info.import_typers[local] = bound
            changed = True
        if local not in info.import_functions and local not in info.functions and (bound_fn := target.import_functions.get(alias.name)):
            info.import_functions[local] = bound_fn
            changed = True
    return changed


def _bind_import(modules: dict[str, ModuleInfo], info: ModuleInfo, node: ast.Import) -> None:
    for alias in node.names:
        if (target := _module_for_dotted(modules, alias.name)) is not None:
            info.import_modules[alias.asname or alias.name.split(".")[-1]] = target.rel


def _bind_import_from(modules: dict[str, ModuleInfo], info: ModuleInfo, node: ast.ImportFrom) -> None:
    target = _import_from_target(modules, info.rel, node)
    if target is None:
        return
    for alias in node.names:
        local = alias.asname or alias.name
        if alias.name in target.functions:
            info.import_functions[local] = (target.rel, alias.name)
        elif alias.name in target.typer_names:
            info.import_typers[local] = (target.rel, alias.name)
        elif (nested := _module_for_dotted(modules, f"{_dotted_from_rel(target.rel)}.{alias.name}")):
            info.import_modules[local] = nested.rel
        elif (rebound := target.import_functions.get(alias.name)):
            info.import_functions[local] = rebound
        elif (remod := target.import_modules.get(alias.name)):
            info.import_modules[local] = remod


def _dotted_from_rel(rel: str) -> str:
    if rel.endswith("/__init__.py"):
        rel = rel[: -len("/__init__.py")]
    elif rel.endswith(".py"):
        rel = rel[:-3]
    return rel.replace("/", ".")


def _import_from_target(modules: dict[str, ModuleInfo], current_rel: str, node: ast.ImportFrom) -> ModuleInfo | None:
    if node.level:
        suffix = _relative_suffix(current_rel, node.level, node.module)
        return _module_for_rel(modules, suffix) if suffix is not None else None
    return _module_for_dotted(modules, node.module) if node.module is not None else None


def _lookup_function(
    modules: dict[str, ModuleInfo], rel: str, name: str, seen: set[tuple[str, str]],
) -> tuple[ModuleInfo, ast.FunctionDef] | None:
    key = (rel, name)
    if key in seen or (module := modules.get(rel)) is None:
        return None
    seen.add(key)
    if (defined := module.functions.get(name)) is not None:
        return module, defined
    if (imported := module.import_functions.get(name)) is None:
        return None
    return _lookup_function(modules, imported[0], imported[1], seen)


def _callee(modules: dict[str, ModuleInfo], module: ModuleInfo, func: ast.expr) -> tuple[ModuleInfo, ast.FunctionDef] | None:
    if isinstance(func, ast.Name):
        if (defined := module.functions.get(func.id)) is not None:
            return module, defined
        imported = module.import_functions.get(func.id)
        return _lookup_function(modules, imported[0], imported[1], set()) if imported else None
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        target_rel = module.import_modules.get(func.value.id)
        return _lookup_function(modules, target_rel, func.attr, set()) if target_rel else None
    return None


def _command_names(node: ast.expr, env: dict[str, EnvValue]) -> tuple[str, ...] | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return (node.value,)
    if isinstance(node, ast.Name):
        bound = env.get(node.id)
        if isinstance(bound, Words):
            return bound.values
    return None


def _bind_loop(target: ast.expr, rows: tuple[tuple[str, ...], ...], env: dict[str, EnvValue]) -> None:
    words = Words(tuple(row[0] for row in rows if row))
    if isinstance(target, ast.Name):
        env[target.id] = words
    elif isinstance(target, ast.Tuple) and target.elts and isinstance(target.elts[0], ast.Name):
        env[target.elts[0].id] = words


class _Walker:
    """Record argparse subcommands reachable from parser construction."""

    def __init__(self, modules: dict[str, ModuleInfo]) -> None:
        self._modules: dict[str, ModuleInfo] = modules
        self.commands: set[str] = set()
        self.command_help: dict[str, str] = {}
        self._stack: set[tuple[str, str]] = set()

    def collect(self, roots: set[tuple[str, str]] | None = None) -> None:
        """Walk every CLI function, or every function without declared scripts."""
        if roots is not None:
            for rel, name in roots:
                module = self._modules.get(rel)
                if module is None:
                    continue
                func = module.functions.get(name)
                if func is not None:
                    _ = self._function(module, func, None)
            return
        standalone = _standalone_mains(self._modules)
        for module in self._modules.values():
            self._walk_module(module, standalone)

    def _walk_module(self, module: ModuleInfo, standalone: frozenset[tuple[str, str]]) -> None:
        """Walk one module's top level and functions, skipping standalone entry points."""
        skip_guard = any(rel == module.rel for rel, _name in standalone)
        body = [stmt for stmt in module.tree.body if not (skip_guard and _is_main_guard(stmt))]
        _ = self._body(body, {}, module)
        for func in module.functions.values():
            if (module.rel, func.name) not in standalone:
                _ = self._function(module, func, None)

    def _function(self, module: ModuleInfo, func: ast.FunctionDef, passed: EnvValue | None) -> EnvValue | None:
        key = (module.rel, func.name)
        if key in self._stack:
            return None
        self._stack.add(key)
        try:
            env: dict[str, EnvValue] = {}
            if passed is not None and func.args.args:
                env[func.args.args[0].arg] = passed
            return self._body(func.body, env, module)
        finally:
            self._stack.remove(key)

    def _call_local(self, local: LocalFunc, call: ast.Call, env: dict[str, EnvValue], module: ModuleInfo) -> EnvValue | None:
        key = (local.module.rel, f"{local.node.lineno}:{local.node.name}")
        if key in self._stack:
            return None
        self._stack.add(key)
        try:
            call_env = dict(local.env)
            for param, arg in zip(local.node.args.args, call.args, strict=False):
                val = self._arg_value(arg, env, module)
                if val is not None:
                    call_env[param.arg] = val
            for kw in call.keywords:
                if kw.arg is not None:
                    val = self._arg_value(kw.value, env, module)
                    if val is not None:
                        call_env[kw.arg] = val
            return self._body(local.node.body, call_env, local.module)
        finally:
            self._stack.remove(key)

    def _arg_value(self, node: ast.expr, env: dict[str, EnvValue], module: ModuleInfo) -> EnvValue | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return Words((node.value,))
        return self._expr(node, env, module)

    def _body(self, body: list[ast.stmt], env: dict[str, EnvValue], module: ModuleInfo) -> EnvValue | None:
        returned: EnvValue | None = None
        for stmt in body:
            value = self._stmt(stmt, env, module)
            if value is not None:
                returned = value
        return returned

    def _stmt(self, stmt: ast.stmt, env: dict[str, EnvValue], module: ModuleInfo) -> EnvValue | None:
        if isinstance(stmt, ast.FunctionDef):
            env[stmt.name] = LocalFunc(stmt, env, module)
        elif isinstance(stmt, ast.Return) and stmt.value is not None:
            return self._expr(stmt.value, env, module)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            self._assign(stmt, env, module)
        elif isinstance(stmt, ast.Expr):
            _ = self._expr(stmt.value, env, module)
        elif isinstance(stmt, ast.For):
            self._for(stmt, env, module)
        else:
            self._compound(stmt, env, module)
        return None

    def _assign(self, stmt: ast.Assign | ast.AnnAssign, env: dict[str, EnvValue], module: ModuleInfo) -> None:
        if isinstance(stmt, ast.Assign):
            target = stmt.targets[0] if len(stmt.targets) == 1 else None
        else:
            target = stmt.target
        if not isinstance(target, ast.Name) or stmt.value is None:
            return
        value = self._expr(stmt.value, env, module)
        if value is not None:
            env[target.id] = value

    def _compound(self, stmt: ast.stmt, env: dict[str, EnvValue], module: ModuleInfo) -> None:
        if isinstance(stmt, ast.If):
            _ = self._body(stmt.body, env, module)
            _ = self._body(stmt.orelse, env, module)
        elif isinstance(stmt, ast.With):
            _ = self._body(stmt.body, env, module)
        elif isinstance(stmt, ast.Try):
            _ = self._body(stmt.body, env, module)
            _ = self._body(stmt.orelse, env, module)
            _ = self._body(stmt.finalbody, env, module)
            for handler in stmt.handlers:
                _ = self._body(handler.body, env, module)

    def _for(self, stmt: ast.For, env: dict[str, EnvValue], module: ModuleInfo) -> None:
        rows = _literal_rows(stmt.iter)
        scoped = dict(env)
        if rows is not None:
            _bind_loop(stmt.target, rows, scoped)
        _ = self._body(stmt.body, scoped, module)
        _ = self._body(stmt.orelse, env, module)

    def _expr(self, node: ast.expr, env: dict[str, EnvValue], module: ModuleInfo) -> EnvValue | None:
        if isinstance(node, ast.Call):
            return self._call(node, env, module)
        if isinstance(node, ast.Name):
            return env.get(node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            owner = env.get(node.value.id)
            if isinstance(owner, Parser) and node.attr == "add_parser":
                return Bound(owner, "add_parser")
            if isinstance(owner, Parser) and node.attr == "add_subparsers":
                return Bound(owner, "add_subparsers")
        return None

    def _call(self, call: ast.Call, env: dict[str, EnvValue], module: ModuleInfo) -> EnvValue | None:
        built = self._parser_call(call, env, module)
        if built is not None:
            return built
        if isinstance(call.func, ast.Name):
            local = env.get(call.func.id)
            if isinstance(local, LocalFunc):
                return self._call_local(local, call, env, module)
            if isinstance(local, Bound):
                return self._bound_call(local, call, env)
        passed = self._first_parser_arg(call, env, module)
        callee = _callee(self._modules, module, call.func)
        if callee is not None:
            return self._function(callee[0], callee[1], passed)
        return None

    def _first_parser_arg(self, call: ast.Call, env: dict[str, EnvValue], module: ModuleInfo) -> EnvValue | None:
        if not call.args:
            return None
        value = self._expr(call.args[0], env, module)
        if isinstance(value, (Parser, Bound)):
            return value
        return None

    def _parser_call(self, call: ast.Call, env: dict[str, EnvValue], module: ModuleInfo) -> EnvValue | None:
        if _is_parser_ctor(call, module.parser_names):
            return Parser("parser", "")
        func = call.func
        if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name):
            return None
        owner = env.get(func.value.id)
        if not isinstance(owner, Parser):
            return None
        if func.attr == "add_parser":
            return self._bound_call(Bound(owner, "add_parser"), call, env)
        if func.attr == "add_subparsers":
            return self._bound_call(Bound(owner, "add_subparsers"), call, env)
        return None

    def _bound_call(self, bound: Bound, call: ast.Call, env: dict[str, EnvValue]) -> EnvValue | None:
        owner = bound.parser
        if bound.method == "add_subparsers" and owner.kind == "parser":
            return Parser("subparsers", owner.path)
        if bound.method != "add_parser" or owner.kind != "subparsers" or not call.args:
            return None
        names = _command_names(call.args[0], env)
        if names is None:
            return None
        paths = tuple(_join_command(owner.path, name) for name in names)
        self.commands.update(paths)
        help_text = _keyword_str(call, "help", env)
        if help_text:
            for path in paths:
                self.command_help.setdefault(path, help_text)
        if len(paths) == 1:
            return Parser("parser", paths[0])
        return None


def _typer_roots(repo: Path, modules: dict[str, ModuleInfo]) -> set[str]:
    """Return command paths from Typer apps that are the practice CLI."""
    commands: dict[tuple[str, str], set[str]] = {}
    edges: dict[tuple[str, str], list[tuple[tuple[str, str], str]]] = {}
    vars_in: dict[str, set[str]] = {}
    for module in modules.values():
        _collect_typer(module, commands, edges, vars_in)
    roots = _select_typer_roots(repo, modules, vars_in, edges)
    found: set[str] = set()
    for root in sorted(roots):
        _walk_typer(root, "", (commands, edges), found, set())
    return found


def _collect_typer(
    module: ModuleInfo, commands: dict[tuple[str, str], set[str]],
    edges: dict[tuple[str, str], list[tuple[tuple[str, str], str]]], vars_in: dict[str, set[str]],
) -> None:
    for node in module.tree.body:
        if isinstance(node, ast.Assign):
            _typer_assign(module, node, vars_in)
        elif isinstance(node, ast.FunctionDef):
            _typer_decorators(module, node, commands)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            _typer_call(module, node.value, commands, edges)


def _typer_assign(module: ModuleInfo, node: ast.Assign, vars_in: dict[str, set[str]]) -> None:
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
        return
    if not isinstance(node.value, ast.Call) or not _is_typer_ctor(node.value):
        return
    vars_in.setdefault(module.rel, set()).add(node.targets[0].id)


def _is_typer_ctor(call: ast.Call) -> bool:
    func = call.func
    return isinstance(func, ast.Attribute) and func.attr == "Typer"


def _typer_decorators(module: ModuleInfo, func: ast.FunctionDef, commands: dict[tuple[str, str], set[str]]) -> None:
    for deco in func.decorator_list:
        if not isinstance(deco, ast.Call):
            continue
        owner = _command_owner(deco.func)
        if owner is None:
            continue
        name = _typer_command_name(deco, func.name.replace("_", "-"))
        if name is not None:
            commands.setdefault((module.rel, owner), set()).add(name)


def _typer_call(
    module: ModuleInfo, call: ast.Call, commands: dict[tuple[str, str], set[str]],
    edges: dict[tuple[str, str], list[tuple[tuple[str, str], str]]],
) -> None:
    if isinstance(call.func, ast.Call):
        owner = _command_owner(call.func.func)
        fallback = _called_name(call)
        if owner is not None and fallback is not None:
            name = _typer_command_name(call.func, fallback)
            if name is not None:
                commands.setdefault((module.rel, owner), set()).add(name)
        return
    if not isinstance(call.func, ast.Attribute) or call.func.attr != "add_typer":
        return
    if not isinstance(call.func.value, ast.Name) or not call.args:
        return
    group = _keyword_str(call, "name")
    target = _resolve_typer_name(module, call.args[0])
    if group is None or target is None:
        return
    source = _resolve_typer_name(module, call.func.value)
    if source is None:
        return
    edges.setdefault(source, []).append((target, group))


def _command_owner(func: ast.expr) -> str | None:
    if isinstance(func, ast.Attribute) and func.attr == "command" and isinstance(func.value, ast.Name):
        return func.value.id
    return None


def _called_name(call: ast.Call) -> str | None:
    if not call.args or not isinstance(call.args[0], ast.Name):
        return None
    return call.args[0].id.replace("_", "-")


def _typer_command_name(call: ast.Call, fallback: str) -> str | None:
    named = _keyword_str(call, "name")
    if named is not None:
        return named
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    return fallback


def _keyword_str(call: ast.Call, name: str, env: Mapping[str, EnvValue] | None = None) -> str | None:
    for keyword in call.keywords:
        if keyword.arg != name:
            continue
        if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
            return keyword.value.value
        if env is not None and isinstance(keyword.value, ast.Name):
            bound = env.get(keyword.value.id)
            if isinstance(bound, Words) and len(bound.values) == 1:
                return bound.values[0]
    return None


def _resolve_typer_name(module: ModuleInfo, node: ast.expr) -> tuple[str, str] | None:
    if not isinstance(node, ast.Name):
        return None
    imported = module.import_typers.get(node.id)
    if imported is not None:
        return imported
    if node.id in module.typer_names:
        return (module.rel, node.id)
    imported_fn = module.import_functions.get(node.id)
    if imported_fn is not None:
        return imported_fn
    imported_module = module.import_modules.get(node.id)
    if imported_module is not None:
        return (imported_module, node.id)
    return (module.rel, node.id)


def _select_typer_roots(
    repo: Path, modules: dict[str, ModuleInfo], vars_in: dict[str, set[str]],
    edges: dict[tuple[str, str], list[tuple[tuple[str, str], str]]],
) -> set[tuple[str, str]]:
    nested = {dest for links in edges.values() for dest, _group in links}
    declared = _script_typer_targets(repo, modules, vars_in)
    if declared:
        return declared
    if _project_scripts(repo):
        return set()
    roots: set[tuple[str, str]] = set()
    for rel, names in vars_in.items():
        for name in names:
            key = (rel, name)
            if key not in nested:
                roots.add(key)
    return roots


def _project_scripts(repo: Path) -> dict[str, str]:
    path = repo / "pyproject.toml"
    if not path.is_file():
        return {}
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        message = f"invalid {path}: {exc}"
        raise CheckError(message) from exc
    project = raw.get("project")
    if not isinstance(project, dict):
        return {}
    scripts = project.get("scripts")
    if not isinstance(scripts, dict):
        return {}
    return {
        str(name): value for name, value in scripts.items() if isinstance(value, str)
    }


def _script_typer_targets(repo: Path, modules: dict[str, ModuleInfo], vars_in: dict[str, set[str]]) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for target in _project_scripts(repo).values():
        module_name, sep, attr = target.partition(":")
        if sep != ":":
            continue
        module = _module_for_dotted(modules, module_name)
        if module is None:
            continue
        if attr in vars_in.get(module.rel, set()):
            found.add((module.rel, attr))
    return found


def _script_argparse_targets(repo: Path, modules: dict[str, ModuleInfo]) -> set[tuple[str, str]]:
    """Return declared console-script functions that are not Typer app objects."""
    found: set[tuple[str, str]] = set()
    for target in _project_scripts(repo).values():
        module_name, sep, attr = target.partition(":")
        if sep != ":":
            continue
        module = _module_for_dotted(modules, module_name)
        if module is None or attr in module.typer_names:
            continue
        function = _lookup_function(modules, module.rel, attr, set())
        if function is not None:
            found.add((function[0].rel, function[1].name))
    return found


def _walk_typer(
    key: tuple[str, str], prefix: str,
    graph: tuple[dict[tuple[str, str], set[str]], dict[tuple[str, str], list[tuple[tuple[str, str], str]]]],
    found: set[str], seen: set[tuple[str, str]],
) -> None:
    if key in seen:
        return
    commands, edges = graph
    seen.add(key)
    try:
        for name in commands.get(key, set()):
            found.add(_join_command(prefix, name))
        for dest, group in edges.get(key, []):
            _walk_typer(dest, _join_command(prefix, group), graph, found, seen)
    finally:
        seen.remove(key)


def _is_main_guard(node: ast.stmt) -> bool:
    if not isinstance(node, ast.If) or not isinstance(test := node.test, ast.Compare):
        return False
    names = [test.left, *test.comparators]
    return any(isinstance(n, ast.Name) and n.id == "__name__" for n in names) and any(
        isinstance(n, ast.Constant) and n.value == "__main__" for n in names
    )


def _standalone_mains(modules: dict[str, ModuleInfo]) -> frozenset[tuple[str, str]]:
    """Return functions run only from their own module's ``__main__`` guard.

    Only modules inside a package count: a package module with its own guard
    is a side tool the package CLI never reaches, while a top-level script is
    itself a shipped command. A function or module that another module
    imports still counts as part of the CLI.
    """
    imported_fns = {bound for info in modules.values() for bound in info.import_functions.values()}
    imported_mods = {rel for info in modules.values() for rel in info.import_modules.values()}
    found: set[tuple[str, str]] = set()
    for info in modules.values():
        if info.rel in imported_mods or info.path.name == "__main__.py" or not (info.path.parent / "__init__.py").is_file():
            continue
        found.update(key for key in _guard_calls(info) if key not in imported_fns)
    return frozenset(found)


def _guard_calls(info: ModuleInfo) -> set[tuple[str, str]]:
    """Return module functions called from the module's ``__main__`` guard."""
    return {
        (info.rel, sub.func.id)
        for node in info.tree.body
        if _is_main_guard(node)
        for sub in ast.walk(node)
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id in info.functions
    }


def _groups(commands: frozenset[str]) -> frozenset[str]:
    """Return command groups, such as ``a`` for ``a b``, that have subcommands."""
    return frozenset(" ".join(c.split()[:i]) for c in commands for i in range(1, len(c.split())))


def _leaf_commands(commands: set[str]) -> frozenset[str]:
    """Drop a group name when the manual lists its subcommands instead."""
    return frozenset(c for c in commands if not any(o.startswith(f"{c} ") for o in commands))


def commands_with_help(repo: Path) -> tuple[frozenset[str], dict[str, str]]:
    """Return shipped CLI subcommands and any discovered argparse help text."""
    modules = _parse_modules(repo)
    typer_commands = _typer_roots(repo, modules)
    found = set(typer_commands)
    scripts = _project_scripts(repo)
    argparse_targets = _script_argparse_targets(repo, modules)
    walker = _Walker(modules)
    if scripts and typer_commands and argparse_targets:
        walker.collect(argparse_targets)
    elif not (scripts and typer_commands):
        walker.collect()
    found.update(walker.commands)
    if found:
        return _leaf_commands(found), walker.command_help
    return frozenset(scripts), {}


def commands_in_repo(repo: Path) -> frozenset[str]:
    """Return shipped CLI subcommands, or console script names when there are none."""
    return commands_with_help(repo)[0]


def _compare_names(practice: str, subject: str, shipped: frozenset[str], documented: frozenset[str]) -> list[Finding]:
    return [
        *(Finding("missing", subject, practice, n) for n in sorted(shipped - documented)),
        *(Finding("removed", subject, practice, n) for n in sorted(documented - shipped)),
    ]


_LONG_FLAG = re.compile(r"--[a-z][a-z0-9-]*")
_CASE_OPTIONS = re.compile(
    r"(?m)^\s*((?:-[-\w]+(?:=\*)?|\w+)(?:\s*\|\s*(?:-[-\w]+(?:=\*)?|\w+))*)\)"
)
_COMMON_OPTIONS = {"--host", "--help"}


def _installer_options(text: str) -> set[str]:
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


def _compare_flags(practice: Practice, manifest: Manifest, installer: str, page: PageInventory) -> list[Finding]:
    findings: list[Finding] = []
    tokens = _host_tokens(installer)
    if tokens:
        shipped_hosts = tokens - _HOST_MODES
        findings.extend(Finding("missing", "flag", practice.practice_id, f"--host={n}") for n in sorted(shipped_hosts - manifest.hosts))
        findings.extend(Finding("removed", "flag", practice.practice_id, f"--host={n}") for n in sorted(manifest.hosts - shipped_hosts))
    host_snippets = page.flag_code if page.has_flag_list else page.install_code
    documented_hosts = frozenset(
        name
        for snippet in host_snippets
        for values in _HOST_VALUE.findall(snippet)
        for name in re.split(r"[,|]", values)
        if name not in {"value", "csv"}
    )
    findings.extend(Finding("removed", "flag", practice.practice_id, f"--host={n}") for n in sorted(documented_hosts - tokens))
    shipped = _installer_options(installer)
    findings.extend(_compare_names(practice.practice_id, "flag", frozenset(shipped), _page_options(page, shipped)))
    return findings


def _compare_nav(practice_id: str, page: PageInventory) -> list[Finding]:
    if not page.has_nav or page.nav_links == _TOOL_NAV:
        return []
    expected = frozenset(f"{h} ({lbl})" for h, lbl in _TOOL_NAV)
    actual = frozenset(f"{h} ({lbl})" for h, lbl in page.nav_links)
    return _compare_names(practice_id, "nav", expected, actual) or [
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
    if not repo.is_dir() or practice.flag in _installer_options(_read_installer(repo)):
        return []
    return [Finding("removed", "flag", practice.practice_id, practice.flag)]


def check_sync(suite_root: Path, repos_root: Path) -> tuple[Finding, ...]:
    """Compare the suite manual and manifest with practice checkouts."""
    manifest = _load_manifest(suite_root)
    if not _siblings_present(repos_root, manifest):
        raise CheckError(f"no sibling checkouts under {repos_root}")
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
        page, skills, commands = _read_page(page_path), _shipped_skills(repo), commands_in_repo(repo)
        documented_skills = page.skills if page.has_skill_list else skills & page.code
        findings.extend(_compare_names(practice.practice_id, "skill", skills, documented_skills))
        documented_commands = page.commands if page.has_command_list else commands & page.code
        findings.extend(_compare_names(practice.practice_id, "command", commands, documented_commands - _groups(commands)))
        findings.extend(_compare_flags(practice, manifest, _read_installer(repo), page))
        findings.extend(_compare_nav(practice.practice_id, page))
    unique = {item.line: item for item in findings}
    return tuple(unique[line] for line in sorted(unique))


def _format_sentence(raw: str, fallback: str) -> str:
    text = " ".join(raw.strip().strip("\"'").split())
    first = text.split(". ", maxsplit=1)[0].rstrip(".") if text else ""
    return f"{first[0].upper()}{first[1:]}." if first else fallback


def _skill_descriptions(repo: Path) -> dict[str, str]:
    return {
        path.parent.name: _skill_desc(path, path.parent.name)
        for pattern in _SKILL_GLOBS
        for path in repo.glob(pattern)
        if not any(part.startswith(".") for part in path.relative_to(repo).parts)
    }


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
                return _format_sentence(rest, fallback)
            block = itertools.takewhile(lambda ln: ln.startswith((" ", "\t")), front[index + 1:])
            return _format_sentence(" ".join(ln.strip() for ln in block), fallback)
    return fallback


def _render_nav(indent: str) -> str:
    inner = f"{indent}  "
    links = "\n".join(f'{inner}<a href="{html.escape(h, quote=True)}">{html.escape(lbl)}</a>' for h, lbl in _TOOL_NAV)
    return f'{indent}<nav aria-label="Main">\n{links}\n{indent}</nav>'


def _render_flags(manifest: Manifest, installer: str) -> str | None:
    tokens, options = _host_tokens(installer), sorted(_installer_options(installer))
    if not tokens and not options:
        return None
    parts: list[str] = []
    if tokens:
        hosts = [h for h in manifest.host_order if h in tokens]
        extras = sorted((tokens - _HOST_MODES) - set(hosts))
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
    groups = _groups(shipped)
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
        rows = "".join(_dl_row(n, _format_sentence(descriptions.get(n, ""), f"{prefix} {n}."), entry_indent, inline=inline_dd) for n in missing)
        line_start = updated.rfind("\n", 0, close_idx) + 1
        insert_at = line_start if updated[line_start:close_idx].strip() == "" else close_idx
        updated = updated[:insert_at] + rows + updated[insert_at:]
    return text[:body_start] + updated + text[end:]


def sync_manual(suite_root: Path, repos_root: Path) -> tuple[Path, ...]:
    """Deterministically sync nav, flags, skills, and commands in docs/tools/*.html."""
    manifest = _load_manifest(suite_root)
    if not _siblings_present(repos_root, manifest):
        raise CheckError(f"no sibling checkouts under {repos_root}")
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
        updated = _sync_flags(updated, _render_flags(manifest, _read_installer(repo)))
        updated = _sync_dl_section(updated, _SKILL_HEADING, _shipped_skills(repo), _skill_descriptions(repo), "Use")
        commands, cmd_help = commands_with_help(repo)
        updated = _sync_dl_section(updated, _COMMAND_HEADING, commands, cmd_help, "Run")
        if updated != original:
            _ = page_path.write_text(updated, encoding="utf-8")
            changed.append(page_path)
    return tuple(sorted(changed))


def _siblings_present(repos_root: Path, manifest: Manifest) -> bool:
    return any(p.repo is not None and (repos_root / p.repo).is_dir() for p in manifest.practices)


def main(argv: list[str] | None = None) -> int:
    """Run the checker or fragment generator from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--suite-root", type=Path, default=None)
    _ = parser.add_argument("--repos-root", type=Path, default=None)
    _ = parser.add_argument("--sync", action="store_true", help="sync generated HTML fragments")
    args = parser.parse_args(argv)
    suite_arg: object = args.suite_root
    suite_root = suite_arg.resolve() if isinstance(suite_arg, Path) else Path(__file__).resolve().parents[1]
    repos_arg: object = args.repos_root
    repos_root = repos_arg if isinstance(repos_arg, Path) else default_repos_root(suite_root)
    try:
        if bool(args.sync):
            for path in sync_manual(suite_root, repos_root):
                _ = sys.stdout.write(f"updated {path.relative_to(suite_root).as_posix()}\n")
        findings = check_sync(suite_root, repos_root)
    except (CheckError, OSError, UnicodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not findings:
        return 0
    _ = sys.stdout.write("".join(f"{item.line}\n" for item in findings))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
