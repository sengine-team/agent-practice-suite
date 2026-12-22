"""List the subcommands that a checkout's command-line tools ship."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from scripts.manual_sync.argparse_walk import Scope, Walker
from scripts.manual_sync.imports import find_function, load_modules, module_for_dotted
from scripts.manual_sync.pymodules import project_scripts
from scripts.manual_sync.typer_apps import typer_commands

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.manual_sync.pymodules import ModuleInfo

def commands_with_help(repo: Path) -> tuple[frozenset[str], dict[str, str]]:
    """Return shipped CLI subcommands and any discovered argparse help text.

    A checkout with no subcommands returns its console script names.
    """
    modules = load_modules(repo)
    scripts = project_scripts(repo)
    targets = _script_targets(modules, scripts)
    found = typer_commands(modules, targets if scripts else None)
    walker = Walker(modules)
    if scripts and found:
        for module, name in targets:
            function = None if name in module.typer_names else find_function(modules, module.rel, name)
            if function is not None:
                _ = walker.walk_function(*function)
    else:
        _walk_all(walker, modules)
    found |= walker.commands
    if found:
        return _leaf_commands(found), walker.command_help
    return frozenset(scripts), {}


def _script_targets(modules: dict[str, ModuleInfo], scripts: dict[str, str]) -> list[tuple[ModuleInfo, str]]:
    """Return the module and object name behind each ``module:name`` script."""
    found: list[tuple[ModuleInfo, str]] = []
    for script in scripts.values():
        dotted, separator, name = script.partition(":")
        module = module_for_dotted(modules, dotted) if separator else None
        if module is not None:
            found.append((module, name))
    return found


def _walk_all(walker: Walker, modules: dict[str, ModuleInfo]) -> None:
    """Walk every module's top level and functions, skipping standalone entry points."""
    standalone = _standalone_mains(modules)
    guarded = {rel for rel, _name in standalone}
    for module in modules.values():
        body = [stmt for stmt in module.tree.body if module.rel not in guarded or not _is_main_guard(stmt)]
        _ = walker.walk_body(body, Scope(module, {}))
        for func in module.functions.values():
            if (module.rel, func.name) not in standalone:
                _ = walker.walk_function(module, func)


def _is_main_guard(node: ast.stmt) -> bool:
    return isinstance(node, ast.If) and ast.unparse(node.test) in {"__name__ == '__main__'", "'__main__' == __name__"}


def _standalone_mains(modules: dict[str, ModuleInfo]) -> frozenset[tuple[str, str]]:
    """Return functions run only from their own module's ``__main__`` guard.

    Only modules inside a package count: a package module with its own guard
    is a side tool the package CLI never reaches, while a top-level script is
    itself a shipped command. A function or module that another module
    imports still counts as part of the CLI.
    """
    imported_fns = {bound for info in modules.values() for bound in info.import_names.values()}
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


def command_groups(commands: frozenset[str]) -> frozenset[str]:
    """Return command groups, such as ``a`` for ``a b``, that have subcommands."""
    return frozenset(" ".join(c.split()[:i]) for c in commands for i in range(1, len(c.split())))


def _leaf_commands(commands: set[str]) -> frozenset[str]:
    """Drop a group name when the manual lists its subcommands instead."""
    return frozenset(c for c in commands if not any(o.startswith(f"{c} ") for o in commands))
