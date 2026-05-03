from __future__ import annotations

import ast


class _CellSymbolVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.defs: set[str] = set()
        self.refs: set[str] = set()
        self.deleted_refs: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.refs.add(node.id)
        elif isinstance(node.ctx, ast.Store):
            self.defs.add(node.id)
        elif isinstance(node.ctx, ast.Del):
            self.deleted_refs.add(node.id)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.defs.add(node.name)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.defs.add(node.name)
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.defs.add(node.name)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.defs.add(alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*":
                continue
            self.defs.add(alias.asname or alias.name)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.defs.add(node.name)
        self.generic_visit(node)


def analyze_source(source: str) -> tuple[set[str], set[str], set[str]]:
    tree = ast.parse(source)
    visitor = _CellSymbolVisitor()
    visitor.visit(tree)
    refs = visitor.refs - visitor.defs
    return visitor.defs, refs, visitor.deleted_refs
