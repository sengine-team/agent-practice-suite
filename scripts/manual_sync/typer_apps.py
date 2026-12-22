"""Find the commands registered on Typer apps."""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from scripts.manual_sync.imports import definition
from scripts.manual_sync.pymodules import const_str, keyword

if TYPE_CHECKING:
    from collections.abc import Iterator

    from scripts.manual_sync.pymodules import ModuleInfo

type App = tuple[str, str]

@dataclass
class _Apps:
    """Commands and named sub-apps of each Typer app, keyed by module path and variable."""

    commands: defaultdict[App, set[str]] = field(default_factory=lambda: defaultdict(set))
    groups: defaultdict[App, list[tuple[App, str]]] = field(default_factory=lambda: defaultdict(list))


def typer_commands(modules: dict[str, ModuleInfo], targets: list[tuple[ModuleInfo, str]] | None) -> set[str]:
    """Return command paths of the Typer apps that are the practice CLI.

    ``targets`` holds the declared console scripts. It is None when the project
    declares none, and then every app that no other app includes is a root.
    """
    apps = _collect(modules)
    if targets is not None:
        roots = {(module.rel, name) for module, name in targets if name in module.typer_names}
    else:
        nested = {app for groups in apps.groups.values() for app, _name in groups}
        roots = {(module.rel, name) for module in modules.values() for name in module.typer_names} - nested
    return {command for root in roots for command in _walk(apps, root, "", frozenset())}


def _collect(modules: dict[str, ModuleInfo]) -> _Apps:
    apps = _Apps()
    for module in modules.values():
        for node in module.tree.body:
            if isinstance(node, ast.FunctionDef):
                for decorator in node.decorator_list:
                    _add_command(apps, module, decorator, node.name)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                _add_call(apps, modules, module, node.value)
    return apps


def _add_command(apps: _Apps, module: ModuleInfo, registration: ast.expr, function: str) -> None:
    """Record ``app.command(...)``, used as a decorator or called on a function."""
    if not isinstance(registration, ast.Call) or not isinstance(registration.func, ast.Attribute):
        return
    owner = registration.func.value
    if registration.func.attr != "command" or not isinstance(owner, ast.Name):
        return
    first = registration.args[0] if registration.args else None
    name = const_str(keyword(registration, "name")) or const_str(first) or function.replace("_", "-")
    apps.commands[module.rel, owner.id].add(name)


def _add_call(apps: _Apps, modules: dict[str, ModuleInfo], module: ModuleInfo, call: ast.Call) -> None:
    """Record ``app.command(...)(function)`` or ``app.add_typer(sub_app, name=...)``."""
    if not call.args or not isinstance(argument := call.args[0], ast.Name):
        return
    func = call.func
    if not isinstance(func, ast.Attribute):
        _add_command(apps, module, func, argument.id)
        return
    group = const_str(keyword(call, "name"))
    if func.attr == "add_typer" and isinstance(func.value, ast.Name) and group is not None:
        owner = definition(modules, module.rel, func.value.id)
        apps.groups[owner].append((definition(modules, module.rel, argument.id), group))


def _walk(apps: _Apps, app: App, prefix: str, seen: frozenset[App]) -> Iterator[str]:
    if app in seen:
        return
    for name in apps.commands.get(app, ()):
        yield f"{prefix}{name}"
    for nested, group in apps.groups.get(app, ()):
        yield from _walk(apps, nested, f"{prefix}{group} " if group else prefix, seen | {app})
