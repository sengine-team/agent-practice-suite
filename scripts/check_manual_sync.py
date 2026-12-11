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
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal, override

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


@dataclass(frozen=True)
class PageInventory:
    """Skills, commands, and install-section text from one manual page."""

    skills: frozenset[str]
    commands: frozenset[str]
    install_text: str
    code: frozenset[str] = frozenset()
    install_code: frozenset[str] = frozenset()
    has_skill_list: bool = False
    has_command_list: bool = False


@dataclass(frozen=True)
class Parser:
    """An argparse parser or subparsers object and its command path."""

    kind: Literal["parser", "subparsers"]
    path: str


@dataclass(frozen=True)
class Words:
    """String literals bound by a for-loop that registers commands."""

    values: tuple[str, ...]


type EnvValue = Parser | Words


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
        message = f"missing {path}"
        raise CheckError(message)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        message = f"invalid suite-manifest.json: {exc}"
        raise CheckError(message) from exc
    if not isinstance(raw, dict):
        message = "suite-manifest.json must be an object"
        raise CheckError(message)
    hosts_raw = raw.get("hosts")
    practices_raw = raw.get("practices")
    if not isinstance(hosts_raw, list) or not all(
        isinstance(item, str) for item in hosts_raw
    ):
        message = "suite-manifest.json hosts must be a list of strings"
        raise CheckError(message)
    if not isinstance(practices_raw, dict):
        message = "suite-manifest.json practices must be an object"
        raise CheckError(message)
    practices = [_read_practice(key, body) for key, body in practices_raw.items()]
    return Manifest(
        hosts=frozenset(hosts_raw),
        practices=tuple(sorted(practices, key=lambda item: item.practice_id)),
    )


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
    flag = body.get("flag")
    attaches = body.get("attaches_to")
    if (
        repo is None
        and isinstance(flag, str)
        and flag
        and isinstance(attaches, str)
        and attaches
    ):
        return Practice(practice_id, None, flag, attaches)
    raise CheckError(f"practice {practice_id} needs a repo or an attached flag")


class _PageParser(HTMLParser):
    """Collect the three inventory sections from one practice page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skills: set[str] = set()
        self.commands: set[str] = set()
        self._install: list[str] = []
        self._code: set[str] = set()
        self._install_code: set[str] = set()
        self._has_skill_list = False
        self._has_command_list = False
        self._capture: str = ""
        self._heading: str = ""
        self._heading_text: list[str] = []
        self._in_dt: bool = False
        self._in_code: bool = False
        self._code_text: list[str] = []

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"h2", "h3"}:
            self._heading = tag
            self._heading_text = []
        elif tag == "dt":
            self._in_dt = True
        elif tag == "code":
            self._in_code = True
            self._code_text = []

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag == self._heading and tag in {"h2", "h3"}:
            self._finish_heading(tag, "".join(self._heading_text).strip())
            self._heading = ""
        elif tag == "code" and self._in_code:
            snippet = "".join(self._code_text).strip()
            text = " ".join(snippet.split())
            self._code.add(snippet)
            if self._capture == "install":
                self._install_code.add(snippet)
            if text and self._in_dt and self._capture == "skill":
                self.skills.add(text)
            elif text and self._in_dt and self._capture == "command":
                self.commands.add(text)
            self._in_code = False
        elif tag == "dt":
            self._in_dt = False

    @override
    def handle_data(self, data: str) -> None:
        if self._heading:
            self._heading_text.append(data)
        elif self._in_code:
            self._code_text.append(data)
        if self._capture == "install" and not self._heading:
            self._install.append(data)

    def _finish_heading(self, tag: str, title: str) -> None:
        if tag == "h2" and title.startswith("Install"):
            self._capture = "install"
        elif tag == "h2":
            self._capture = ""
        elif tag == "h3" and title == _SKILL_HEADING:
            self._has_skill_list = True
            self._capture = "skill"
        elif tag == "h3" and title == _COMMAND_HEADING:
            self._has_command_list = True
            self._capture = "command"
        elif tag == "h3" and self._capture in {"skill", "command"}:
            self._capture = ""

    def inventory(self) -> PageInventory:
        """Return the sections collected from the page."""
        return PageInventory(
            skills=frozenset(self.skills),
            commands=frozenset(self.commands),
            install_text="".join(self._install),
            code=frozenset(self._code),
            install_code=frozenset(self._install_code),
            has_skill_list=self._has_skill_list,
            has_command_list=self._has_command_list,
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
        return frozenset(
            token
            for token in match.group(1).split("|")
            if "<" not in token
            and ">" not in token
            and token.casefold() != "csv"
            and token != ""
        )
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
    return (
        isinstance(func, ast.Name)
        and (func.id == "ArgumentParser" or func.id in custom_names)
    ) or (isinstance(func, ast.Attribute) and func.attr == "ArgumentParser")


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
            if any(
                part.startswith(".") or part in {"tests", "dist", "mutants"}
                for part in parts
            ):
                continue
            found.append(path)
    return sorted(found)


def _parse_modules(repo: Path) -> dict[str, ModuleInfo]:
    modules: dict[str, ModuleInfo] = {}
    for path in _python_files(repo):
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            message = f"cannot read Python source {path}: {exc}"
            raise CheckError(message) from exc
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            message = f"invalid Python source {path}: {exc.msg}"
            raise CheckError(message) from exc
        rel = path.relative_to(repo).as_posix()
        functions = {
            node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)
        }
        modules[rel] = ModuleInfo(
            path=path,
            rel=rel,
            tree=tree,
            functions=functions,
            import_functions={},
            import_modules={},
            parser_names=_custom_parser_names(tree),
            typer_names=_assigned_typer_names(tree),
            import_typers={},
        )
    _bind_imports(modules)
    return modules


def _assigned_typer_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if (
            isinstance(target, ast.Name)
            and isinstance(node.value, ast.Call)
            and _is_typer_ctor(node.value)
        ):
            names.add(target.id)
    return names


def _module_for_dotted(
    modules: dict[str, ModuleInfo], dotted: str
) -> ModuleInfo | None:
    suffix_py = dotted.replace(".", "/") + ".py"
    suffix_init = dotted.replace(".", "/") + "/__init__.py"
    found = [
        info
        for info in modules.values()
        if _rel_matches(info.rel, suffix_py) or _rel_matches(info.rel, suffix_init)
    ]
    if not found:
        return None
    return min(found, key=lambda info: len(info.rel))


def _module_for_rel(modules: dict[str, ModuleInfo], rel: str) -> ModuleInfo | None:
    direct = modules.get(rel)
    if direct is not None:
        return direct
    init = rel[:-3] + "/__init__.py" if rel.endswith(".py") else None
    if init is not None and init in modules:
        return modules[init]
    found = [info for info in modules.values() if _rel_matches(info.rel, rel)]
    if not found:
        return None
    return min(found, key=lambda info: len(info.rel))


def _relative_suffix(current_rel: str, level: int, module: str | None) -> str | None:
    parts = current_rel.split("/")[:-1]
    up = level - 1
    if up > len(parts):
        return None
    if up:
        parts = parts[:-up]
    if module is not None:
        parts.extend(module.split("."))
    if not parts:
        return None
    return "/".join(parts) + ".py"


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


def _copy_reexport(
    modules: dict[str, ModuleInfo],
    info: ModuleInfo,
    node: ast.ImportFrom,
) -> bool:
    target = _import_from_target(modules, info.rel, node)
    if target is None:
        return False
    changed = False
    for alias in node.names:
        local = alias.asname or alias.name
        if local not in info.import_typers:
            bound = target.import_typers.get(alias.name)
            if bound is not None:
                info.import_typers[local] = bound
                changed = True
        if local not in info.import_functions and local not in info.functions:
            bound_fn = target.import_functions.get(alias.name)
            if bound_fn is not None:
                info.import_functions[local] = bound_fn
                changed = True
    return changed


def _bind_import(
    modules: dict[str, ModuleInfo], info: ModuleInfo, node: ast.Import
) -> None:
    for alias in node.names:
        target = _module_for_dotted(modules, alias.name)
        if target is None:
            continue
        info.import_modules[alias.asname or alias.name.split(".")[-1]] = target.rel


def _bind_import_from(
    modules: dict[str, ModuleInfo],
    info: ModuleInfo,
    node: ast.ImportFrom,
) -> None:
    target = _import_from_target(modules, info.rel, node)
    if target is None:
        return
    for alias in node.names:
        local = alias.asname or alias.name
        if alias.name in target.functions:
            info.import_functions[local] = (target.rel, alias.name)
            continue
        if alias.name in target.typer_names:
            info.import_typers[local] = (target.rel, alias.name)
            continue
        nested = _module_for_dotted(
            modules, f"{_dotted_from_rel(target.rel)}.{alias.name}"
        )
        if nested is not None:
            info.import_modules[local] = nested.rel
            continue
        rebound = target.import_functions.get(alias.name)
        if rebound is not None:
            info.import_functions[local] = rebound
            continue
        remod = target.import_modules.get(alias.name)
        if remod is not None:
            info.import_modules[local] = remod


def _dotted_from_rel(rel: str) -> str:
    if rel.endswith("/__init__.py"):
        rel = rel[: -len("/__init__.py")]
    elif rel.endswith(".py"):
        rel = rel[:-3]
    return rel.replace("/", ".")


def _import_from_target(
    modules: dict[str, ModuleInfo],
    current_rel: str,
    node: ast.ImportFrom,
) -> ModuleInfo | None:
    if node.level:
        suffix = _relative_suffix(current_rel, node.level, node.module)
        if suffix is None:
            return None
        return _module_for_rel(modules, suffix)
    if node.module is None:
        return None
    return _module_for_dotted(modules, node.module)


def _lookup_function(
    modules: dict[str, ModuleInfo],
    rel: str,
    name: str,
    seen: set[tuple[str, str]],
) -> tuple[ModuleInfo, ast.FunctionDef] | None:
    key = (rel, name)
    if key in seen:
        return None
    seen.add(key)
    module = modules.get(rel)
    if module is None:
        return None
    defined = module.functions.get(name)
    if defined is not None:
        return module, defined
    imported = module.import_functions.get(name)
    if imported is None:
        return None
    return _lookup_function(modules, imported[0], imported[1], seen)


def _callee(
    modules: dict[str, ModuleInfo],
    module: ModuleInfo,
    func: ast.expr,
) -> tuple[ModuleInfo, ast.FunctionDef] | None:
    if isinstance(func, ast.Name):
        defined = module.functions.get(func.id)
        if defined is not None:
            return module, defined
        imported = module.import_functions.get(func.id)
        if imported is None:
            return None
        return _lookup_function(modules, imported[0], imported[1], set())
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        target_rel = module.import_modules.get(func.value.id)
        if target_rel is None:
            return None
        return _lookup_function(modules, target_rel, func.attr, set())
    return None


def _command_names(node: ast.expr, env: dict[str, EnvValue]) -> tuple[str, ...] | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return (node.value,)
    if isinstance(node, ast.Name):
        bound = env.get(node.id)
        if isinstance(bound, Words):
            return bound.values
    return None


def _bind_loop(
    target: ast.expr, rows: tuple[tuple[str, ...], ...], env: dict[str, EnvValue]
) -> None:
    words = Words(tuple(row[0] for row in rows if row))
    if isinstance(target, ast.Name):
        env[target.id] = words
    elif (
        isinstance(target, ast.Tuple)
        and target.elts
        and isinstance(target.elts[0], ast.Name)
    ):
        env[target.elts[0].id] = words


class _Walker:
    """Record argparse subcommands reachable from parser construction."""

    def __init__(self, modules: dict[str, ModuleInfo]) -> None:
        self._modules: dict[str, ModuleInfo] = modules
        self.commands: set[str] = set()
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
                    self._function(module, func, None)
            return
        for module in self._modules.values():
            self._body(module.tree.body, {}, module)
            for func in module.functions.values():
                self._function(module, func, None)

    def _function(
        self,
        module: ModuleInfo,
        func: ast.FunctionDef,
        passed: EnvValue | None,
    ) -> None:
        key = (module.rel, func.name)
        if key in self._stack:
            return
        self._stack.add(key)
        try:
            env: dict[str, EnvValue] = {}
            if passed is not None and func.args.args:
                env[func.args.args[0].arg] = passed
            self._body(func.body, env, module)
        finally:
            self._stack.remove(key)

    def _body(
        self, body: list[ast.stmt], env: dict[str, EnvValue], module: ModuleInfo
    ) -> None:
        for stmt in body:
            self._stmt(stmt, env, module)

    def _stmt(
        self, stmt: ast.stmt, env: dict[str, EnvValue], module: ModuleInfo
    ) -> None:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            value = self._expr(stmt.value, env, module)
            target = stmt.targets[0]
            if isinstance(target, ast.Name) and value is not None:
                env[target.id] = value
        elif (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.value
        ):
            value = self._expr(stmt.value, env, module)
            if value is not None:
                env[stmt.target.id] = value
        elif isinstance(stmt, ast.Expr):
            _ = self._expr(stmt.value, env, module)
        elif isinstance(stmt, ast.If):
            self._body(stmt.body, env, module)
            self._body(stmt.orelse, env, module)
        elif isinstance(stmt, ast.For):
            self._for(stmt, env, module)
        elif isinstance(stmt, ast.With):
            self._body(stmt.body, env, module)
        elif isinstance(stmt, ast.Try):
            self._body(stmt.body, env, module)
            self._body(stmt.orelse, env, module)
            self._body(stmt.finalbody, env, module)
            for handler in stmt.handlers:
                self._body(handler.body, env, module)

    def _for(self, stmt: ast.For, env: dict[str, EnvValue], module: ModuleInfo) -> None:
        rows = _literal_rows(stmt.iter)
        scoped = dict(env)
        if rows is not None:
            _bind_loop(stmt.target, rows, scoped)
        self._body(stmt.body, scoped, module)
        self._body(stmt.orelse, env, module)

    def _expr(
        self, node: ast.expr, env: dict[str, EnvValue], module: ModuleInfo
    ) -> EnvValue | None:
        if isinstance(node, ast.Call):
            return self._call(node, env, module)
        if isinstance(node, ast.Name):
            return env.get(node.id)
        return None

    def _call(
        self, call: ast.Call, env: dict[str, EnvValue], module: ModuleInfo
    ) -> EnvValue | None:
        built = self._parser_call(call, env, module)
        if built is not None:
            return built
        passed = self._first_parser_arg(call, env, module)
        callee = _callee(self._modules, module, call.func)
        if callee is not None:
            self._function(callee[0], callee[1], passed)
        return None

    def _first_parser_arg(
        self,
        call: ast.Call,
        env: dict[str, EnvValue],
        module: ModuleInfo,
    ) -> EnvValue | None:
        if not call.args:
            return None
        value = self._expr(call.args[0], env, module)
        if isinstance(value, Parser):
            return value
        return None

    def _parser_call(
        self,
        call: ast.Call,
        env: dict[str, EnvValue],
        module: ModuleInfo,
    ) -> EnvValue | None:
        if _is_parser_ctor(call, module.parser_names):
            return Parser("parser", "")
        func = call.func
        if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name):
            return None
        owner = env.get(func.value.id)
        if not isinstance(owner, Parser):
            return None
        if func.attr == "add_subparsers" and owner.kind == "parser":
            return Parser("subparsers", owner.path)
        if func.attr != "add_parser" or owner.kind != "subparsers" or not call.args:
            return None
        names = _command_names(call.args[0], env)
        if names is None:
            return None
        paths = tuple(_join_command(owner.path, name) for name in names)
        self.commands.update(paths)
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
        _walk_typer(root, "", commands, edges, found, set())
    return found


def _collect_typer(
    module: ModuleInfo,
    commands: dict[tuple[str, str], set[str]],
    edges: dict[tuple[str, str], list[tuple[tuple[str, str], str]]],
    vars_in: dict[str, set[str]],
) -> None:
    for node in module.tree.body:
        if isinstance(node, ast.Assign):
            _typer_assign(module, node, vars_in)
        elif isinstance(node, ast.FunctionDef):
            _typer_decorators(module, node, commands)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            _typer_call(module, node.value, commands, edges)


def _typer_assign(
    module: ModuleInfo, node: ast.Assign, vars_in: dict[str, set[str]]
) -> None:
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
        return
    if not isinstance(node.value, ast.Call) or not _is_typer_ctor(node.value):
        return
    vars_in.setdefault(module.rel, set()).add(node.targets[0].id)


def _is_typer_ctor(call: ast.Call) -> bool:
    func = call.func
    return isinstance(func, ast.Attribute) and func.attr == "Typer"


def _typer_decorators(
    module: ModuleInfo,
    func: ast.FunctionDef,
    commands: dict[tuple[str, str], set[str]],
) -> None:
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
    module: ModuleInfo,
    call: ast.Call,
    commands: dict[tuple[str, str], set[str]],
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
    if (
        isinstance(func, ast.Attribute)
        and func.attr == "command"
        and isinstance(func.value, ast.Name)
    ):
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
    if (
        call.args
        and isinstance(call.args[0], ast.Constant)
        and isinstance(call.args[0].value, str)
    ):
        return call.args[0].value
    return fallback


def _keyword_str(call: ast.Call, name: str) -> str | None:
    for keyword in call.keywords:
        if keyword.arg != name:
            continue
        if isinstance(keyword.value, ast.Constant) and isinstance(
            keyword.value.value, str
        ):
            return keyword.value.value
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
    repo: Path,
    modules: dict[str, ModuleInfo],
    vars_in: dict[str, set[str]],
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


def _script_typer_targets(
    repo: Path,
    modules: dict[str, ModuleInfo],
    vars_in: dict[str, set[str]],
) -> set[tuple[str, str]]:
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


def _script_argparse_targets(
    repo: Path, modules: dict[str, ModuleInfo]
) -> set[tuple[str, str]]:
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
    key: tuple[str, str],
    prefix: str,
    commands: dict[tuple[str, str], set[str]],
    edges: dict[tuple[str, str], list[tuple[tuple[str, str], str]]],
    found: set[str],
    seen: set[tuple[str, str]],
) -> None:
    if key in seen:
        return
    seen.add(key)
    try:
        for name in commands.get(key, set()):
            found.add(_join_command(prefix, name))
        for dest, group in edges.get(key, []):
            _walk_typer(
                dest, _join_command(prefix, group), commands, edges, found, seen
            )
    finally:
        seen.remove(key)


def _leaf_commands(commands: set[str]) -> frozenset[str]:
    """Drop a group name when the manual lists its subcommands instead."""
    return frozenset(
        command
        for command in commands
        if not any(other.startswith(f"{command} ") for other in commands)
    )


def commands_in_repo(repo: Path) -> frozenset[str]:
    """Return shipped CLI subcommands, or console script names when there are none."""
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
        return _leaf_commands(found)
    return frozenset(scripts)


def _compare_names(
    practice: str,
    subject: str,
    shipped: frozenset[str],
    documented: frozenset[str],
) -> list[Finding]:
    findings: list[Finding] = []
    for name in sorted(shipped - documented):
        findings.append(Finding("missing", subject, practice, name))
    for name in sorted(documented - shipped):
        findings.append(Finding("removed", subject, practice, name))
    return findings


_LONG_FLAG = re.compile(r"--[a-z][a-z0-9-]*")
_CASE_OPTIONS = re.compile(
    r"(?m)^\s*((?:-[-\w]+(?:=\*)?|\w+)(?:\s*\|\s*(?:-[-\w]+(?:=\*)?|\w+))*)\)"
)
_COMMON_OPTIONS = {"--host", "--help"}


def _installer_options(text: str) -> set[str]:
    options: set[str] = set()
    declarations = _CASE_OPTIONS.findall(text)
    declarations.extend(re.findall(r"(?im)^.*?usage:[^\n]*install\.sh([^\n]*)", text))
    declarations.extend(
        re.findall(r"""\.add_argument\(\s*((?:["']-[\w-]+["']\s*,?\s*)+)""", text)
    )
    declarations.extend(
        re.findall(
            r"(?im)^[ \t]*# *(--[\w-]+(?: (?:and|or) --[\w-]+)*) (?:are|is) (?:names?|aliases?) for ",
            text,
        )
    )
    for declaration in declarations:
        options.update(_LONG_FLAG.findall(declaration))
    return options - _COMMON_OPTIONS


def _page_options(page: PageInventory, shipped: set[str]) -> frozenset[str]:
    documented: set[str] = set()
    for snippet in page.code:
        if not snippet:
            continue
        first = snippet.split(maxsplit=1)[0]
        flag = _LONG_FLAG.match(first)
        if flag and (snippet in page.install_code or flag[0] in shipped):
            documented.add(flag[0])
        for line in snippet.splitlines():
            invocation = re.match(
                r"(?:bash |sh )?(?:\./)?install\.sh\s+(.*)", line.strip()
            )
            if invocation:
                documented.update(_LONG_FLAG.findall(invocation[1]))
    return frozenset(documented - _COMMON_OPTIONS)


def _compare_flags(
    practice: Practice,
    manifest: Manifest,
    installer: str,
    page: PageInventory,
) -> list[Finding]:
    findings: list[Finding] = []
    tokens = _host_tokens(installer)
    if tokens:
        shipped_hosts = tokens - _HOST_MODES
        for name in sorted(shipped_hosts - manifest.hosts):
            findings.append(
                Finding("missing", "flag", practice.practice_id, f"--host={name}")
            )
        for name in sorted(manifest.hosts - shipped_hosts):
            findings.append(
                Finding("removed", "flag", practice.practice_id, f"--host={name}")
            )
    documented_hosts = frozenset(
        name
        for values in _HOST_VALUE.findall(page.install_text)
        for name in re.split(r"[,|]", values)
        if name not in {"value", "csv"}
    )
    for name in sorted(documented_hosts - tokens):
        findings.append(
            Finding("removed", "flag", practice.practice_id, f"--host={name}")
        )
    shipped = _installer_options(installer)
    documented = _page_options(page, shipped)
    findings.extend(
        _compare_names(practice.practice_id, "flag", frozenset(shipped), documented),
    )
    return findings


def _page_findings(suite_root: Path, practices: tuple[Practice, ...]) -> list[Finding]:
    findings: list[Finding] = []
    tools = suite_root / "docs" / "tools"
    repo_ids = {
        practice.practice_id for practice in practices if practice.repo is not None
    }
    for practice_id in sorted(repo_ids):
        path = tools / f"{practice_id}.html"
        if not path.is_file():
            findings.append(
                Finding(
                    "missing", "page", practice_id, f"docs/tools/{practice_id}.html"
                ),
            )
    if tools.is_dir():
        for path in sorted(tools.glob("*.html")):
            if path.stem not in repo_ids:
                findings.append(
                    Finding("removed", "page", path.stem, f"docs/tools/{path.name}"),
                )
    return findings


def _flag_practice_findings(
    practice: Practice,
    practices: tuple[Practice, ...],
    repos_root: Path,
) -> list[Finding]:
    if practice.flag is None or practice.attaches_to is None:
        return []
    attached = next(
        (item for item in practices if item.practice_id == practice.attaches_to),
        None,
    )
    if attached is None or attached.repo is None:
        return [Finding("removed", "flag", practice.practice_id, practice.flag)]
    if not (repos_root / attached.repo).is_dir():
        return []
    text = _read_installer(repos_root / attached.repo)
    if practice.flag in _installer_options(text):
        return []
    return [Finding("removed", "flag", practice.practice_id, practice.flag)]


def check_sync(suite_root: Path, repos_root: Path) -> tuple[Finding, ...]:
    """Compare the suite manual and manifest with practice checkouts."""
    manifest = _load_manifest(suite_root)
    if not _siblings_present(repos_root, manifest):
        raise CheckError(f"no sibling checkouts under {repos_root}")
    findings = _page_findings(suite_root, manifest.practices)
    for practice in manifest.practices:
        findings.extend(
            _flag_practice_findings(practice, manifest.practices, repos_root)
        )
        if practice.repo is None:
            continue
        repo = repos_root / practice.repo
        if not repo.is_dir():
            findings.append(
                Finding("missing", "checkout", practice.practice_id, practice.repo)
            )
            continue
        page_path = suite_root / "docs" / "tools" / f"{practice.practice_id}.html"
        if not page_path.is_file():
            continue
        page = _read_page(page_path)
        skills = _shipped_skills(repo)
        commands = commands_in_repo(repo)
        findings.extend(
            _compare_names(
                practice.practice_id,
                "skill",
                skills,
                page.skills if page.has_skill_list else skills & page.code,
            ),
        )
        findings.extend(
            _compare_names(
                practice.practice_id,
                "command",
                commands,
                page.commands if page.has_command_list else commands & page.code,
            ),
        )
        findings.extend(_compare_flags(practice, manifest, _read_installer(repo), page))
    unique = {item.line: item for item in findings}
    return tuple(unique[line] for line in sorted(unique))


def _siblings_present(repos_root: Path, manifest: Manifest) -> bool:
    return any(
        practice.repo is not None and (repos_root / practice.repo).is_dir()
        for practice in manifest.practices
    )


def main(argv: list[str] | None = None) -> int:
    """Run the checker from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--suite-root", type=Path, default=None)
    _ = parser.add_argument("--repos-root", type=Path, default=None)
    args = parser.parse_args(argv)
    suite_arg: object = args.suite_root
    suite_root = (
        suite_arg.resolve()
        if isinstance(suite_arg, Path)
        else Path(__file__).resolve().parents[1]
    )
    repos_arg: object = args.repos_root
    repos_root = (
        repos_arg if isinstance(repos_arg, Path) else default_repos_root(suite_root)
    )
    try:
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
