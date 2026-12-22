"""Parse a checkout's Python files and read its declared console scripts."""

from __future__ import annotations

import ast
import tomllib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from scripts.manual_sync.model import CheckError

if TYPE_CHECKING:
    from pathlib import Path

_SCAN_ROOTS = ("src", "scripts", "plugin/scripts")


@dataclass
class ModuleInfo:
    """Parsed Python module and the names the command walks need."""

    path: Path
    rel: str
    tree: ast.Module
    functions: dict[str, ast.FunctionDef]
    parser_names: frozenset[str]
    typer_names: frozenset[str]
    import_names: dict[str, tuple[str, str]] = field(default_factory=dict)
    import_modules: dict[str, str] = field(default_factory=dict)


def const_str(node: ast.expr | None) -> str | None:
    """Return the value of a string literal."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def keyword(call: ast.Call, name: str) -> ast.expr | None:
    """Return the value passed for a keyword argument."""
    return next((item.value for item in call.keywords if item.arg == name), None)


def is_parser_ctor(call: ast.Call, custom_names: frozenset[str]) -> bool:
    """Tell whether a call makes an ArgumentParser or a local subclass of it."""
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


def _assigned_typer_names(tree: ast.Module) -> frozenset[str]:
    return frozenset(
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(call := node.value, ast.Call)
        if isinstance(call.func, ast.Attribute) and call.func.attr == "Typer"
        for target in node.targets
        if len(node.targets) == 1 and isinstance(target, ast.Name)
    )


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


def parse_modules(repo: Path) -> dict[str, ModuleInfo]:
    """Parse the checkout's Python files, keyed by path from its root."""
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
        modules[rel] = ModuleInfo(path, rel, tree, funcs, _custom_parser_names(tree), _assigned_typer_names(tree), {})
    return modules


def project_scripts(repo: Path) -> dict[str, str]:
    """Return the console scripts declared in pyproject.toml."""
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
