from __future__ import annotations

import ast
import builtins
from dataclasses import dataclass


def _bound_names_from_target(target: ast.expr) -> set[str]:
    names: set[str] = set()
    if isinstance(target, ast.Name):
        names.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            names.update(_bound_names_from_target(elt))
    elif isinstance(target, ast.Starred):
        names.update(_bound_names_from_target(target.value))
    return names


@dataclass
class _CollectedBindings:
    bound_names: set[str]
    global_names: set[str]
    nonlocal_names: set[str]


class _BindingCollector(ast.NodeVisitor):
    def __init__(self) -> None:
        self.bound_names: set[str] = set()
        self.global_names: set[str] = set()
        self.nonlocal_names: set[str] = set()

    def collect_statements(self, body: list[ast.stmt]) -> _CollectedBindings:
        for stmt in body:
            self.visit(stmt)
        return _CollectedBindings(
            bound_names=set(self.bound_names),
            global_names=set(self.global_names),
            nonlocal_names=set(self.nonlocal_names),
        )

    def collect_expr(self, expr: ast.expr) -> _CollectedBindings:
        self.visit(expr)
        return _CollectedBindings(
            bound_names=set(self.bound_names),
            global_names=set(self.global_names),
            nonlocal_names=set(self.nonlocal_names),
        )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.bound_names.add(node.name)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.bound_names.add(node.name)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.bound_names.add(node.name)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.bound_names.add(alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*":
                continue
            self.bound_names.add(alias.asname or alias.name)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self.bound_names.update(_bound_names_from_target(target))
        self.visit(node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self.bound_names.update(_bound_names_from_target(node.target))
        if node.value is not None:
            self.visit(node.value)
        self.visit(node.annotation)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self.bound_names.update(_bound_names_from_target(node.target))
        self.visit(node.value)

    def visit_For(self, node: ast.For) -> None:
        self.bound_names.update(_bound_names_from_target(node.target))
        self.visit(node.iter)
        for stmt in node.body:
            self.visit(stmt)
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self.bound_names.update(_bound_names_from_target(node.target))
        self.visit(node.iter)
        for stmt in node.body:
            self.visit(stmt)
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars is not None:
                self.bound_names.update(_bound_names_from_target(item.optional_vars))
        for stmt in node.body:
            self.visit(stmt)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars is not None:
                self.bound_names.update(_bound_names_from_target(item.optional_vars))
        for stmt in node.body:
            self.visit(stmt)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.bound_names.add(node.name)
        if node.type is not None:
            self.visit(node.type)
        for stmt in node.body:
            self.visit(stmt)

    def visit_Global(self, node: ast.Global) -> None:
        self.global_names.update(node.names)

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self.nonlocal_names.update(node.names)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.bound_names.update(_bound_names_from_target(node.target))
        self.visit(node.value)

    def visit_ListComp(self, node: ast.ListComp) -> None:
        return

    def visit_SetComp(self, node: ast.SetComp) -> None:
        return

    def visit_DictComp(self, node: ast.DictComp) -> None:
        return

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        return

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return


def _argument_names(args: ast.arguments) -> set[str]:
    names = {arg.arg for arg in args.posonlyargs}
    names.update(arg.arg for arg in args.args)
    names.update(arg.arg for arg in args.kwonlyargs)
    if args.vararg is not None:
        names.add(args.vararg.arg)
    if args.kwarg is not None:
        names.add(args.kwarg.arg)
    return names


@dataclass
class _Scope:
    kind: str
    bound_names: set[str]
    global_names: set[str]
    nonlocal_names: set[str]


class _CellSymbolVisitor(ast.NodeVisitor):
    def __init__(self, module_bound_names: set[str]) -> None:
        self.module_defs: set[str] = set()
        self.module_refs: set[str] = set()
        self.module_deleted_refs: set[str] = set()
        self._builtin_names = set(dir(builtins))
        self._scopes: list[_Scope] = [
            _Scope(
                kind="module",
                bound_names=set(module_bound_names),
                global_names=set(),
                nonlocal_names=set(),
            )
        ]

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self._record_load(node.id)
        elif isinstance(node.ctx, ast.Store):
            self._record_store(node.id)
        elif isinstance(node.ctx, ast.Del):
            self._record_delete(node.id)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._record_store(node.name)
        for deco in node.decorator_list:
            self.visit(deco)
        for default in node.args.defaults:
            self.visit(default)
        for default in node.args.kw_defaults:
            if default is not None:
                self.visit(default)
        for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            if arg.annotation is not None:
                self.visit(arg.annotation)
        if node.args.vararg is not None and node.args.vararg.annotation is not None:
            self.visit(node.args.vararg.annotation)
        if node.args.kwarg is not None and node.args.kwarg.annotation is not None:
            self.visit(node.args.kwarg.annotation)
        if node.returns is not None:
            self.visit(node.returns)

        collected = _BindingCollector().collect_statements(node.body)
        local_bound = _argument_names(node.args) | collected.bound_names
        self._push_scope(
            _Scope(
                kind="function",
                bound_names=local_bound,
                global_names=collected.global_names,
                nonlocal_names=collected.nonlocal_names,
            )
        )
        for stmt in node.body:
            self.visit(stmt)
        self._pop_scope()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.visit_FunctionDef(node)  # type: ignore[arg-type]

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._record_store(node.name)
        for deco in node.decorator_list:
            self.visit(deco)
        for base in node.bases:
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword.value)

        collected = _BindingCollector().collect_statements(node.body)
        self._push_scope(
            _Scope(
                kind="class",
                bound_names=collected.bound_names,
                global_names=collected.global_names,
                nonlocal_names=collected.nonlocal_names,
            )
        )
        for stmt in node.body:
            self.visit(stmt)
        self._pop_scope()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._record_store(alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*":
                continue
            self._record_store(alias.asname or alias.name)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self._record_store(node.name)
        if node.type is not None:
            self.visit(node.type)
        for stmt in node.body:
            self.visit(stmt)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        for default in node.args.defaults:
            self.visit(default)
        for default in node.args.kw_defaults:
            if default is not None:
                self.visit(default)

        collected = _BindingCollector().collect_expr(node.body)
        local_bound = _argument_names(node.args) | collected.bound_names
        self._push_scope(
            _Scope(
                kind="lambda",
                bound_names=local_bound,
                global_names=collected.global_names,
                nonlocal_names=collected.nonlocal_names,
            )
        )
        self.visit(node.body)
        self._pop_scope()

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comprehension(node.elt, node.generators)

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._visit_comprehension(node.elt, node.generators)

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._visit_comprehension(node.elt, node.generators)

    def visit_DictComp(self, node: ast.DictComp) -> None:
        targets = set()
        for generator in node.generators:
            targets.update(_bound_names_from_target(generator.target))
        self._push_scope(
            _Scope(
                kind="comprehension",
                bound_names=targets,
                global_names=set(),
                nonlocal_names=set(),
            )
        )
        self.visit(node.key)
        self.visit(node.value)
        for generator in node.generators:
            self.visit(generator)
        self._pop_scope()

    def _visit_comprehension(
        self, expr: ast.expr, generators: list[ast.comprehension]
    ) -> None:
        targets = set()
        for generator in generators:
            targets.update(_bound_names_from_target(generator.target))
        self._push_scope(
            _Scope(
                kind="comprehension",
                bound_names=targets,
                global_names=set(),
                nonlocal_names=set(),
            )
        )
        self.visit(expr)
        for generator in generators:
            self.visit(generator)
        self._pop_scope()

    def _push_scope(self, scope: _Scope) -> None:
        self._scopes.append(scope)

    def _pop_scope(self) -> None:
        self._scopes.pop()

    def _record_store(self, name: str) -> None:
        current = self._scopes[-1]
        if current.kind == "module" or name in current.global_names:
            self.module_defs.add(name)
            self._scopes[0].bound_names.add(name)
            return
        current.bound_names.add(name)

    def _record_delete(self, name: str) -> None:
        current = self._scopes[-1]
        if current.kind == "module" or name in current.global_names:
            self.module_deleted_refs.add(name)

    def _record_load(self, name: str) -> None:
        if name in self._builtin_names:
            return
        if self._is_resolved(name):
            return
        self.module_refs.add(name)

    def _is_resolved(self, name: str) -> bool:
        for scope in reversed(self._scopes):
            if scope.kind != "module":
                if name in scope.global_names:
                    return name in self._scopes[0].bound_names
                if name in scope.nonlocal_names:
                    continue
                if name in scope.bound_names:
                    return True
                continue
            return name in scope.bound_names
        return False

    @property
    def defs(self) -> set[str]:
        return self.module_defs

    @property
    def refs(self) -> set[str]:
        return self.module_refs

    @property
    def deleted_refs(self) -> set[str]:
        return self.module_deleted_refs


def analyze_source(source: str) -> tuple[set[str], set[str], set[str]]:
    tree = ast.parse(source)
    module_bindings = _BindingCollector().collect_statements(tree.body)
    visitor = _CellSymbolVisitor(module_bindings.bound_names)
    visitor.visit(tree)
    return visitor.defs, visitor.refs, visitor.deleted_refs
