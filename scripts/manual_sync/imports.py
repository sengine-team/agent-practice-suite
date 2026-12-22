"""Resolve names that one module of a checkout imports from another."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from scripts.manual_sync.pymodules import parse_modules

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.manual_sync.pymodules import ModuleInfo

def load_modules(repo: Path) -> dict[str, ModuleInfo]:
    """Parse a checkout's modules and record what each one imports."""
    modules = parse_modules(repo)
    for info in modules.values():
        for node in info.tree.body:
            if isinstance(node, ast.Import):
                _bind_import(modules, info, node)
            elif isinstance(node, ast.ImportFrom):
                _bind_import_from(modules, info, node)
    return modules


def _module_at(modules: dict[str, ModuleInfo], base: str) -> ModuleInfo | None:
    return modules.get(f"{base}.py") or modules.get(f"{base}/__init__.py")


def module_for_dotted(modules: dict[str, ModuleInfo], dotted: str) -> ModuleInfo | None:
    """Find an absolute import's module under any source root, shortest path first."""
    base = "/" + dotted.replace(".", "/")
    suffixes = (f"{base}.py", f"{base}/__init__.py")
    found = [info for info in modules.values() if f"/{info.rel}".endswith(suffixes)]
    return min(found, key=lambda info: len(info.rel), default=None)


def _import_from_target(modules: dict[str, ModuleInfo], rel: str, node: ast.ImportFrom) -> ModuleInfo | None:
    dotted = node.module or ""
    if node.level == 0:
        return module_for_dotted(modules, dotted)
    package = rel.split("/")[: -node.level]
    return _module_at(modules, "/".join([*package, *dotted.split(".")]).rstrip("/"))


def _bind_import(modules: dict[str, ModuleInfo], info: ModuleInfo, node: ast.Import) -> None:
    for alias in node.names:
        if (target := module_for_dotted(modules, alias.name)) is not None:
            info.import_modules[alias.asname or alias.name.split(".")[-1]] = target.rel


def _bind_import_from(modules: dict[str, ModuleInfo], info: ModuleInfo, node: ast.ImportFrom) -> None:
    target = _import_from_target(modules, info.rel, node)
    if target is None:
        return
    package = target.rel.removesuffix("/__init__.py").removesuffix(".py")
    for alias in node.names:
        local = alias.asname or alias.name
        info.import_names[local] = (target.rel, alias.name)
        if alias.name in target.functions or alias.name in target.typer_names:
            continue
        if (nested := _module_at(modules, f"{package}/{alias.name}")) is not None:
            info.import_modules[local] = nested.rel


def definition(modules: dict[str, ModuleInfo], rel: str, name: str) -> tuple[str, str]:
    """Follow imports and re-exports of a name to the module that defines it."""
    seen: set[tuple[str, str]] = set()
    while (rel, name) not in seen and name not in modules[rel].functions:
        seen.add((rel, name))
        rel, name = modules[rel].import_names.get(name, (rel, name))
    return rel, name


def find_function(modules: dict[str, ModuleInfo], rel: str, name: str) -> tuple[ModuleInfo, ast.FunctionDef] | None:
    """Return the function a name refers to, and its module."""
    rel, name = definition(modules, rel, name)
    function = modules[rel].functions.get(name)
    return (modules[rel], function) if function is not None else None


def _find_module(modules: dict[str, ModuleInfo], rel: str, name: str) -> str | None:
    """Return the module a name refers to, following re-exports."""
    seen: set[tuple[str, str]] = set()
    while (rel, name) not in seen:
        if (owner := modules[rel].import_modules.get(name)) is not None:
            return owner
        seen.add((rel, name))
        rel, name = modules[rel].import_names.get(name, (rel, name))
    return None


def find_callee(modules: dict[str, ModuleInfo], module: ModuleInfo, func: ast.expr) -> tuple[ModuleInfo, ast.FunctionDef] | None:
    """Return the function that a call such as ``name()`` or ``module.name()`` runs."""
    if isinstance(func, ast.Name):
        return find_function(modules, module.rel, func.id)
    if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name):
        return None
    owner = _find_module(modules, module.rel, func.value.id)
    return find_function(modules, owner, func.attr) if owner is not None else None
