from __future__ import annotations

import json
from pathlib import Path

from ipynb_linter.analysis import analyze_source
from ipynb_linter.cli import main
from ipynb_linter.graph import DirectedGraph
from ipynb_linter.lint import lint_notebook
from ipynb_linter.models import CellData
from ipynb_linter.notebook import load_code_cells


def _write_notebook(path: Path, cells: list[dict[str, object]]) -> None:
    notebook = {
        "cells": cells,
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    path.write_text(json.dumps(notebook), encoding="utf-8")


def test_load_code_cells_filters_non_code_and_normalizes_source(tmp_path: Path) -> None:
    nb_path = tmp_path / "notebook.ipynb"
    _write_notebook(
        nb_path,
        [
            {
                "cell_type": "markdown",
                "source": ["# title"],
            },
            {
                "cell_type": "code",
                "id": "alpha",
                "source": ["x = 1\n", "y = x + 1\n"],
            },
            {
                "cell_type": "code",
                "source": "z = y + 1\n",
            },
        ],
    )

    code_cells = load_code_cells(nb_path)

    assert code_cells == [
        ("alpha", "x = 1\ny = x + 1\n"),
        ("cell-2", "z = y + 1\n"),
    ]


def test_analyze_source_extracts_defs_refs_and_deleted_refs() -> None:
    source = "\n".join(
        [
            "import os as operating_system",
            "from math import sqrt",
            "x = 1",
            "z = x + unknown_name",
            "del z",
        ]
    )

    defs, refs, deleted_refs = analyze_source(source)

    assert defs == {"operating_system", "sqrt", "x", "z"}
    assert refs == {"unknown_name"}
    assert deleted_refs == {"z"}


def test_analyze_source_function_locals_and_params_are_not_notebook_symbols() -> None:
    source = "\n".join(
        [
            "def ray_blob_intersection(x, y, center_x, center_y, angle_rad):",
            "    direction = np.array([np.cos(angle_rad), np.sin(angle_rad)])",
            "    origin = np.array([center_x, center_y])",
            "    closest_t = np.inf",
            "    closest_point = None",
            "    xs = np.r_[x, x[0]]",
            "    ys = np.r_[y, y[0]]",
            "    for i in range(len(xs) - 1):",
            "        p1 = np.array([xs[i], ys[i]])",
            "        p2 = np.array([xs[i + 1], ys[i + 1]])",
            "        segment = p2 - p1",
            "        A = np.column_stack([direction, -segment])",
            "        b = p1 - origin",
            "        try:",
            "            t, u = np.linalg.solve(A, b)",
            "        except np.linalg.LinAlgError:",
            "            continue",
            "        if t >= 0 and 0 <= u <= 1:",
            "            if t < closest_t:",
            "                closest_t = t",
            "                closest_point = origin + t * direction",
            "    return closest_point",
        ]
    )

    defs, refs, deleted_refs = analyze_source(source)

    assert defs == {"ray_blob_intersection"}
    assert refs == {"np"}
    assert deleted_refs == set()


def test_analyze_source_excludes_function_param_and_builtin_refs() -> None:
    source = "\n".join(
        [
            "def f(items):",
            "    for i in items:",
            "        p1 = i",
            "        print(p1)",
        ]
    )

    defs, refs, deleted_refs = analyze_source(source)

    assert defs == {"f"}
    assert refs == set()
    assert deleted_refs == set()


def test_directed_graph_builds_edges_and_closure() -> None:
    graph = DirectedGraph()

    graph.register_cell(
        CellData(
            cell_id="A",
            index=0,
            source="x = 1",
            defs={"x"},
            refs=set(),
            deleted_refs=set(),
        )
    )
    graph.register_cell(
        CellData(
            cell_id="B",
            index=1,
            source="y = x + 1",
            defs={"y"},
            refs={"x"},
            deleted_refs=set(),
        )
    )
    graph.register_cell(
        CellData(
            cell_id="C",
            index=2,
            source="z = y + 1",
            defs={"z"},
            refs={"y"},
            deleted_refs=set(),
        )
    )

    assert graph.parents["B"] == {"A"}
    assert graph.parents["C"] == {"B"}
    assert graph.children["A"] == {"B"}
    assert graph.ancestors("C") == {"A", "B"}
    assert graph.descendants("A") == {"B", "C"}


def test_lint_notebook_reports_cycle_and_multiple_definitions(tmp_path: Path) -> None:
    nb_path = tmp_path / "cycle.ipynb"
    _write_notebook(
        nb_path,
        [
            {
                "cell_type": "code",
                "id": "A",
                "source": ["x = 1\n"],
            },
            {
                "cell_type": "code",
                "id": "B",
                "source": ["y = x + 1\n"],
            },
            {
                "cell_type": "code",
                "id": "C",
                "source": ["x = y + 1\n"],
            },
        ],
    )

    result = lint_notebook(str(nb_path))

    assert len(result.multiple_definitions) == 1
    assert result.multiple_definitions[0].name == "x"
    assert set(result.multiple_definitions[0].cells) == {"A", "C"}

    assert len(result.cycles) >= 1
    cycle_edges = {
        (edge.parent, edge.child)
        for edge in result.cycles[0].edges_with_vars
    }
    assert cycle_edges == {("B", "C"), ("C", "B")}


def test_lint_notebook_does_not_flag_multiple_defs_for_function_locals(
    tmp_path: Path,
) -> None:
    nb_path = tmp_path / "locals.ipynb"
    _write_notebook(
        nb_path,
        [
            {
                "cell_type": "code",
                "id": "A",
                "source": [
                    "def f():\n",
                    "    i = 1\n",
                    "    p1 = i\n",
                    "    p2 = p1 + 1\n",
                    "    return p2\n",
                ],
            },
            {
                "cell_type": "code",
                "id": "B",
                "source": [
                    "def g():\n",
                    "    i = 2\n",
                    "    p1 = i\n",
                    "    p2 = p1 + 1\n",
                    "    return p2\n",
                ],
            },
        ],
    )

    result = lint_notebook(str(nb_path))
    names = {violation.name for violation in result.multiple_definitions}

    assert "i" not in names
    assert "p1" not in names
    assert "p2" not in names


def test_lint_notebook_handles_delete_dependency(tmp_path: Path) -> None:
    nb_path = tmp_path / "delete.ipynb"
    _write_notebook(
        nb_path,
        [
            {
                "cell_type": "code",
                "id": "A",
                "source": ["x = 1\n"],
            },
            {
                "cell_type": "code",
                "id": "B",
                "source": ["print(x)\n"],
            },
            {
                "cell_type": "code",
                "id": "C",
                "source": ["del x\n"],
            },
        ],
    )

    result = lint_notebook(str(nb_path))

    assert result.parents["B"] == {"A"}
    assert result.parents["C"] == {"B"}
    assert result.cycles == []


def test_cli_prints_json(monkeypatch, capsys, tmp_path: Path) -> None:
    nb_path = tmp_path / "simple.ipynb"
    _write_notebook(
        nb_path,
        [
            {
                "cell_type": "code",
                "id": "A",
                "source": ["x = 1\n"],
            }
        ],
    )

    monkeypatch.setattr(
        "sys.argv",
        ["ipynb-lint", str(nb_path), "--indent", "0"],
    )
    main()

    stdout = capsys.readouterr().out
    data = json.loads(stdout)
    assert "cells" in data
    assert "violations" in data
    assert data["violations"]["cycles"] == []


def test_lint_notebook_reports_useless_cell_rules(tmp_path: Path) -> None:
    nb_path = tmp_path / "useless.ipynb"
    _write_notebook(
        nb_path,
        [
            {"cell_type": "code", "id": "A", "source": ["   \n"]},
            {"cell_type": "code", "id": "B", "source": ["# comment only\n"]},
            {"cell_type": "code", "id": "C", "source": ["123\n"]},
            {"cell_type": "code", "id": "D", "source": ["import math\n"]},
            {"cell_type": "code", "id": "E", "source": ["x = 1\n"]},
            {"cell_type": "code", "id": "F", "source": ["print(x)\n"]},
            {"cell_type": "code", "id": "G", "source": ["y = 1\n"]},
            {"cell_type": "code", "id": "H", "source": ["y = 2\n"]},
            {"cell_type": "code", "id": "I", "source": ["x = 1\n"]},
            {
                "cell_type": "code",
                "id": "J",
                "source": ["if False:\n", "    z = 1\n"],
            },
            {"cell_type": "code", "id": "K", "source": ["...\n"]},
        ],
    )

    result = lint_notebook(str(nb_path))
    codes = {violation.code for violation in result.rule_violations}

    assert "USELESS_EMPTY_CELL" in codes
    assert "USELESS_COMMENT_ONLY_CELL" in codes
    assert "USELESS_LITERAL_EXPR" in codes
    assert "USELESS_IMPORT_ONLY_UNUSED" in codes
    assert "USELESS_ASSIGNMENT_UNUSED" in codes
    assert "USELESS_PRINT_ONLY" in codes
    assert "USELESS_SHADOWED_DEFINITION" in codes
    assert "USELESS_REPEATED_ASSIGNMENT" in codes
    assert "USELESS_DEAD_BRANCH" in codes
    assert "USELESS_PASS_ONLY" in codes


def test_useless_assignment_rule_ignores_cells_with_obvious_side_effects(
    tmp_path: Path,
) -> None:
    nb_path = tmp_path / "side_effect.ipynb"
    _write_notebook(
        nb_path,
        [
            {
                "cell_type": "code",
                "id": "A",
                "source": ["blob = display_random_blob()\n"],
            },
        ],
    )

    result = lint_notebook(str(nb_path))
    codes = {violation.code for violation in result.rule_violations}

    assert "USELESS_ASSIGNMENT_UNUSED" not in codes


def test_lint_notebook_supports_rule_json_config(tmp_path: Path) -> None:
    nb_path = tmp_path / "config.ipynb"
    _write_notebook(
        nb_path,
        [
            {"cell_type": "code", "id": "A", "source": ["\n"]},
            {"cell_type": "code", "id": "B", "source": ["print('hello')\n"]},
        ],
    )

    config_path = tmp_path / "rules.json"
    config_path.write_text(
        json.dumps(
            {
                "rules": {
                    "USELESS_EMPTY_CELL": {
                        "enabled": True,
                        "severity": "error",
                    },
                    "USELESS_PRINT_ONLY": {"enabled": False},
                }
            }
        ),
        encoding="utf-8",
    )

    result = lint_notebook(str(nb_path), rules_config_path=str(config_path))
    by_code = {violation.code: violation for violation in result.rule_violations}

    assert by_code["USELESS_EMPTY_CELL"].severity == "error"
    assert "USELESS_PRINT_ONLY" not in by_code
