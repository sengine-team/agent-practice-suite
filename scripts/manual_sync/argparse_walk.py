"""Follow argparse parser construction and record the subcommands it adds."""

from __future__ import annotations

import ast
import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from scripts.manual_sync.imports import find_callee
from scripts.manual_sync.pymodules import const_str, is_parser_ctor, keyword

if TYPE_CHECKING:
    from collections.abc import Sequence

    from scripts.manual_sync.pymodules import ModuleInfo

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
class Bound:
    """``parser.add_subparsers`` or ``subparsers.add_parser``, not called yet."""

    owner: Parser


@dataclass(frozen=True)
class Scope:
    """A module and the values bound to names at one point in it."""

    module: ModuleInfo
    env: dict[str, EnvValue]


@dataclass(frozen=True)
class LocalFunc:
    """A nested helper function and the scope that encloses it."""

    node: ast.FunctionDef
    scope: Scope


type EnvValue = Parser | Words | LocalFunc | Bound

_BUILDERS = {("parser", "add_subparsers"), ("subparsers", "add_parser")}


def _first(node: ast.expr) -> ast.expr:
    return node.elts[0] if isinstance(node, ast.Tuple | ast.List) and node.elts else node


def _words(node: ast.expr | None, scope: Scope) -> tuple[str, ...]:
    """Return the strings an expression can hold, or nothing when unknown."""
    if (text := const_str(node)) is not None:
        return (text,)
    bound = scope.env.get(node.id) if isinstance(node, ast.Name) else None
    return bound.values if isinstance(bound, Words) else ()


def _named_value(node: ast.expr, scope: Scope) -> EnvValue | None:
    if isinstance(node, ast.Name):
        return scope.env.get(node.id)
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        owner = scope.env.get(node.value.id)
        if isinstance(owner, Parser) and (owner.kind, node.attr) in _BUILDERS:
            return Bound(owner)
    return None


class Walker:
    """Record argparse subcommands reachable from parser construction."""

    def __init__(self, modules: dict[str, ModuleInfo]) -> None:
        self._modules: dict[str, ModuleInfo] = modules
        self.commands: set[str] = set()
        self.command_help: dict[str, str] = {}
        self._stack: set[tuple[str, int]] = set()

    def walk_function(self, module: ModuleInfo, func: ast.FunctionDef, passed: EnvValue | None = None) -> EnvValue | None:
        """Walk a module function, binding ``passed`` to its first parameter."""
        env: dict[str, EnvValue] = {}
        if passed is not None and func.args.args:
            env[func.args.args[0].arg] = passed
        return self._enter(func, Scope(module, env))

    def walk_body(self, body: Sequence[ast.stmt], scope: Scope) -> EnvValue | None:
        """Walk statements in order and return the last value they return."""
        returned: EnvValue | None = None
        for stmt in body:
            returned = self._stmt(stmt, scope) or returned
        return returned

    def _enter(self, func: ast.FunctionDef, scope: Scope) -> EnvValue | None:
        """Walk a function body unless it is already being walked."""
        key = (scope.module.rel, func.lineno)
        if key in self._stack:
            return None
        self._stack.add(key)
        try:
            return self.walk_body(func.body, scope)
        finally:
            self._stack.remove(key)

    def _call_local(self, local: LocalFunc, call: ast.Call, scope: Scope) -> EnvValue | None:
        env = dict(local.scope.env)
        names = (param.arg for param in local.node.args.args)
        named = ((item.arg, item.value) for item in call.keywords if item.arg is not None)
        for name, node in itertools.chain(zip(names, call.args, strict=False), named):
            text = const_str(node)
            value = self._expr(node, scope) if text is None else Words((text,))
            if value is not None:
                env[name] = value
        return self._enter(local.node, Scope(local.scope.module, env))

    def _stmt(self, stmt: ast.stmt, scope: Scope) -> EnvValue | None:
        if isinstance(stmt, ast.FunctionDef):
            scope.env[stmt.name] = LocalFunc(stmt, scope)
        elif isinstance(stmt, ast.Return) and stmt.value is not None:
            return self._expr(stmt.value, scope)
        elif isinstance(stmt, ast.Assign | ast.AnnAssign):
            self._assign(stmt, scope)
        elif isinstance(stmt, ast.Expr):
            _ = self._expr(stmt.value, scope)
        elif isinstance(stmt, ast.For):
            self._for(stmt, scope)
        elif isinstance(stmt, ast.If | ast.With | ast.Try):
            self._nested(stmt, scope)
        return None

    def _assign(self, stmt: ast.Assign | ast.AnnAssign, scope: Scope) -> None:
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        if len(targets) != 1 or not isinstance(target := targets[0], ast.Name) or stmt.value is None:
            return
        value = self._expr(stmt.value, scope)
        if value is not None:
            scope.env[target.id] = value

    def _nested(self, node: ast.If | ast.With | ast.Try | ast.ExceptHandler, scope: Scope) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ExceptHandler):
                self._nested(child, scope)
            elif isinstance(child, ast.stmt):
                _ = self._stmt(child, scope)

    def _for(self, stmt: ast.For, scope: Scope) -> None:
        inner = Scope(scope.module, dict(scope.env))
        target = _first(stmt.target)
        if isinstance(stmt.iter, ast.Tuple | ast.List) and isinstance(target, ast.Name):
            words = [const_str(_first(item)) for item in stmt.iter.elts]
            known = tuple(word for word in words if word is not None)
            if len(known) == len(words):
                inner.env[target.id] = Words(known)
        _ = self.walk_body(stmt.body, inner)
        _ = self.walk_body(stmt.orelse, scope)

    def _expr(self, node: ast.expr, scope: Scope) -> EnvValue | None:
        return self._call(node, scope) if isinstance(node, ast.Call) else _named_value(node, scope)

    def _call(self, call: ast.Call, scope: Scope) -> EnvValue | None:
        if is_parser_ctor(call, scope.module.parser_names):
            return Parser("parser", "")
        target = _named_value(call.func, scope)
        if isinstance(target, LocalFunc):
            return self._call_local(target, call, scope)
        if isinstance(target, Bound):
            return self._build(target.owner, call, scope)
        passed = self._expr(call.args[0], scope) if call.args else None
        callee = find_callee(self._modules, scope.module, call.func)
        if callee is None:
            return None
        return self.walk_function(*callee, passed if isinstance(passed, Parser | Bound) else None)

    def _build(self, owner: Parser, call: ast.Call, scope: Scope) -> EnvValue | None:
        """Return the object that add_subparsers or add_parser makes."""
        if owner.kind == "parser":
            return Parser("subparsers", owner.path)
        names = _words(call.args[0], scope) if call.args else ()
        paths = [f"{owner.path} {name}".lstrip() for name in names]
        self.commands.update(paths)
        help_texts = _words(keyword(call, "help"), scope)
        if len(help_texts) == 1 and help_texts[0]:
            for path in paths:
                _ = self.command_help.setdefault(path, help_texts[0])
        return Parser("parser", paths[0]) if len(paths) == 1 else None
