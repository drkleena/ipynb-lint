from __future__ import annotations

import ast
import json
from dataclasses import dataclass
from pathlib import Path

RULE_CODES = (
    "USELESS_EMPTY_CELL",
    "USELESS_COMMENT_ONLY_CELL",
    "USELESS_LITERAL_EXPR",
    "USELESS_IMPORT_ONLY_UNUSED",
    "USELESS_ASSIGNMENT_UNUSED",
    "USELESS_PRINT_ONLY",
    "USELESS_SHADOWED_DEFINITION",
    "USELESS_REPEATED_ASSIGNMENT",
    "USELESS_DEAD_BRANCH",
    "USELESS_PASS_ONLY",
)


@dataclass(frozen=True)
class RuleSetting:
    enabled: bool
    severity: str


@dataclass(frozen=True)
class RuleViolation:
    code: str
    cell_id: str
    message: str
    severity: str


def _default_rule_settings() -> dict[str, RuleSetting]:
    return {code: RuleSetting(enabled=True, severity="warning") for code in RULE_CODES}


def load_rule_settings(path: str | Path | None = None) -> dict[str, RuleSetting]:
    settings = _default_rule_settings()
    if path is None:
        return settings

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    raw_rules = payload.get("rules", payload)
    if not isinstance(raw_rules, dict):
        return settings

    for code, default in settings.items():
        override = raw_rules.get(code)
        if not isinstance(override, dict):
            continue

        enabled = override.get("enabled", default.enabled)
        severity = override.get("severity", default.severity)

        if not isinstance(enabled, bool):
            enabled = default.enabled
        if severity not in {"warning", "error"}:
            severity = default.severity

        settings[code] = RuleSetting(enabled=enabled, severity=severity)

    return settings


def detect_useless_rules(
    cells_in_order: list[tuple[str, str, set[str], set[str]]],
    settings: dict[str, RuleSetting],
) -> list[RuleViolation]:
    violations: list[RuleViolation] = []

    parsed_cells: list[ast.Module] = [ast.parse(source) for _, source, _, _ in cells_in_order]
    downstream_refs_by_idx = _downstream_refs(cells_in_order)

    def add(code: str, cell_id: str, message: str) -> None:
        rule = settings.get(code)
        if rule is None or not rule.enabled:
            return
        violations.append(
            RuleViolation(
                code=code,
                cell_id=cell_id,
                message=message,
                severity=rule.severity,
            )
        )

    seen_assignment_dumps: set[str] = set()
    def_indices: dict[str, list[int]] = {}
    ref_indices: dict[str, list[int]] = {}

    for idx, (_, _, defs, refs) in enumerate(cells_in_order):
        for name in defs:
            def_indices.setdefault(name, []).append(idx)
        for name in refs:
            ref_indices.setdefault(name, []).append(idx)

    for idx, (cell_id, source, defs, refs) in enumerate(cells_in_order):
        tree = parsed_cells[idx]
        stripped = source.strip()

        if stripped == "":
            add("USELESS_EMPTY_CELL", cell_id, "Cell is empty or whitespace only.")

        if stripped and len(tree.body) == 0:
            add(
                "USELESS_COMMENT_ONLY_CELL",
                cell_id,
                "Cell only contains comments.",
            )

        if _is_literal_only_cell(tree):
            add(
                "USELESS_LITERAL_EXPR",
                cell_id,
                "Cell only evaluates a literal value.",
            )

        if _is_print_only_cell(tree, defs):
            add(
                "USELESS_PRINT_ONLY",
                cell_id,
                "Cell only prints/displays values and defines nothing.",
            )

        if _is_pass_only_cell(tree):
            add(
                "USELESS_PASS_ONLY",
                cell_id,
                "Cell only contains pass/ellipsis placeholder code.",
            )

        if _contains_dead_branch(tree):
            add(
                "USELESS_DEAD_BRANCH",
                cell_id,
                "Cell contains dead branch code (always-false condition).",
            )

        imported_names = _top_level_imported_names(tree)
        if imported_names:
            downstream = downstream_refs_by_idx[idx]
            if imported_names.issubset(defs) and imported_names.isdisjoint(downstream):
                non_import_statements = [
                    stmt
                    for stmt in tree.body
                    if not isinstance(stmt, (ast.Import, ast.ImportFrom))
                ]
                if not non_import_statements:
                    add(
                        "USELESS_IMPORT_ONLY_UNUSED",
                        cell_id,
                        "Cell only imports modules/names that are never used downstream.",
                    )

        if (
            defs
            and defs.isdisjoint(downstream_refs_by_idx[idx])
            and not _has_obvious_side_effects(tree)
        ):
            add(
                "USELESS_ASSIGNMENT_UNUSED",
                cell_id,
                "Cell defines names that are never used by later cells.",
            )

        repeated_assignments: list[str] = []
        assign_dumps = _top_level_assignment_dumps(tree)
        for dump in assign_dumps:
            if dump in seen_assignment_dumps:
                repeated_assignments.append(dump)

        if assign_dumps and len(repeated_assignments) == len(assign_dumps):
            other_statements = [
                stmt
                for stmt in tree.body
                if not isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign))
            ]
            if not other_statements:
                add(
                    "USELESS_REPEATED_ASSIGNMENT",
                    cell_id,
                    "Cell repeats assignments already made earlier.",
                )

        seen_assignment_dumps.update(assign_dumps)

        for name in defs:
            next_def = _first_index_after(def_indices.get(name, []), idx)
            next_ref = _first_index_after(ref_indices.get(name, []), idx)
            if next_def is None:
                continue
            if next_ref is None or next_def < next_ref:
                add(
                    "USELESS_SHADOWED_DEFINITION",
                    cell_id,
                    f"Name '{name}' is redefined before it is used.",
                )
                break

    return violations


def _downstream_refs(
    cells_in_order: list[tuple[str, str, set[str], set[str]]],
) -> list[set[str]]:
    downstream: list[set[str]] = [set() for _ in cells_in_order]
    seen: set[str] = set()
    for idx in range(len(cells_in_order) - 1, -1, -1):
        downstream[idx] = set(seen)
        seen.update(cells_in_order[idx][3])
    return downstream


def _is_literal_only_cell(tree: ast.Module) -> bool:
    if len(tree.body) != 1:
        return False

    stmt = tree.body[0]
    if not isinstance(stmt, ast.Expr):
        return False

    try:
        ast.literal_eval(stmt.value)
        return True
    except Exception:
        return False


def _is_print_only_cell(tree: ast.Module, defs: set[str]) -> bool:
    if defs or not tree.body:
        return False

    for stmt in tree.body:
        if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
            return False

        func = stmt.value.func
        if isinstance(func, ast.Name):
            if func.id not in {"print", "display", "pprint", "ic"}:
                return False
        else:
            return False

    return True


def _is_pass_only_cell(tree: ast.Module) -> bool:
    if not tree.body:
        return False

    for stmt in tree.body:
        if isinstance(stmt, ast.Pass):
            continue
        if (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and stmt.value.value is Ellipsis
        ):
            continue
        return False

    return True


def _contains_dead_branch(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.While)) and _is_always_false(node.test):
            return True
    return False


class _ImmediateCallVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.has_call = False

    def visit_Call(self, node: ast.Call) -> None:
        self.has_call = True

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return


def _has_obvious_side_effects(tree: ast.Module) -> bool:
    visitor = _ImmediateCallVisitor()
    for stmt in tree.body:
        visitor.visit(stmt)
        if visitor.has_call:
            return True
    return False


def _is_always_false(expr: ast.expr) -> bool:
    if isinstance(expr, ast.Constant):
        return bool(expr.value) is False
    return False


def _top_level_imported_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                if alias.name == "*":
                    continue
                names.add(alias.asname or alias.name)
    return names


def _top_level_assignment_dumps(tree: ast.Module) -> list[str]:
    dumps: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            dumps.append(ast.dump(stmt, include_attributes=False))
    return dumps


def _first_index_after(indices: list[int], idx: int) -> int | None:
    for candidate in indices:
        if candidate > idx:
            return candidate
    return None
