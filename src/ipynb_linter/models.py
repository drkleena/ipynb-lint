from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CellData:
    cell_id: str
    index: int
    source: str
    defs: set[str]
    refs: set[str]
    deleted_refs: set[str]


@dataclass(frozen=True)
class Edge:
    parent: str
    child: str


@dataclass(frozen=True)
class EdgeWithVars:
    parent: str
    variables: tuple[str, ...]
    child: str


@dataclass(frozen=True)
class CycleViolation:
    edges_with_vars: tuple[EdgeWithVars, ...]


@dataclass(frozen=True)
class MultipleDefinitionViolation:
    name: str
    cells: tuple[str, ...]


@dataclass(frozen=True)
class RuleViolation:
    code: str
    cell_id: str
    message: str
    severity: str


@dataclass
class LintResult:
    cells: dict[str, CellData] = field(default_factory=dict)
    parents: dict[str, set[str]] = field(default_factory=dict)
    children: dict[str, set[str]] = field(default_factory=dict)
    definitions: dict[str, set[str]] = field(default_factory=dict)
    cycles: list[CycleViolation] = field(default_factory=list)
    multiple_definitions: list[MultipleDefinitionViolation] = field(
        default_factory=list
    )
    rule_violations: list[RuleViolation] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        cells = {
            cid: {
                "index": cell.index,
                "defs": sorted(cell.defs),
                "refs": sorted(cell.refs),
                "deleted_refs": sorted(cell.deleted_refs),
            }
            for cid, cell in self.cells.items()
        }

        edges = []
        for parent, child_ids in self.children.items():
            for child in sorted(child_ids):
                edges.append({"parent": parent, "child": child})

        cycles = [
            {
                "edges_with_vars": [
                    {
                        "parent": edge.parent,
                        "variables": list(edge.variables),
                        "child": edge.child,
                    }
                    for edge in cycle.edges_with_vars
                ]
            }
            for cycle in self.cycles
        ]

        multiply_defined = [
            {"name": violation.name, "cells": list(violation.cells)}
            for violation in self.multiple_definitions
        ]

        rule_violations = [
            {
                "code": violation.code,
                "cell_id": violation.cell_id,
                "message": violation.message,
                "severity": violation.severity,
            }
            for violation in self.rule_violations
        ]

        return {
            "cells": cells,
            "edges": edges,
            "definitions": {
                name: sorted(cids) for name, cids in self.definitions.items()
            },
            "violations": {
                "cycles": cycles,
                "multiple_definitions": multiply_defined,
                "rule_violations": rule_violations,
            },
        }
