from __future__ import annotations

import json
from pathlib import Path


def load_code_cells(ipynb_path: str | Path) -> list[tuple[str, str]]:
    path = Path(ipynb_path)
    with path.open("r", encoding="utf-8") as f:
        notebook = json.load(f)

    cells = notebook.get("cells", [])
    code_cells: list[tuple[str, str]] = []
    for idx, cell in enumerate(cells):
        if cell.get("cell_type") != "code":
            continue

        raw_source = cell.get("source", "")
        source = "".join(raw_source) if isinstance(raw_source, list) else str(raw_source)

        cell_id = cell.get("id") or f"cell-{idx}"
        code_cells.append((str(cell_id), source))

    return code_cells
