# ipynb-dag-linter

A Python library and CLI that lints Jupyter notebooks by:

- building a cell dependency graph (`parent -> child` means child depends on parent)
- reporting DAG violations:
  - cycles
  - multiple definitions of the same symbol across cells

The implementation is inspired by marimo's dataflow internals (`graph`, `edges`, `definitions`, `cycles`, and `validate_graph` patterns).

## Install

```bash
uv sync --dev
```

## CLI Usage

```bash
uv run ipynb-lint notebook.ipynb
```

```bash
uv run ipynb-lint notebook.ipynb --rules-config lint_rules.json
```

## Run Tests

```bash
uv run pytest -q
```

Output is JSON with:

- `cells`: defs/refs/deleted_refs by cell
- `edges`: dependency edges
- `definitions`: symbol -> defining cells
- `violations.cycles`
- `violations.multiple_definitions`
- `violations.rule_violations`: rule code, cell id, message, severity (`warning`/`error`)

## Rule Configuration

Create or edit a JSON file (for example [`lint_rules.json`](lint_rules.json)) to configure rules:

```json
{
  "rules": {
    "USELESS_EMPTY_CELL": {"enabled": true, "severity": "error"},
    "USELESS_PRINT_ONLY": {"enabled": false, "severity": "warning"}
  }
}
```

- `enabled`: turn a rule on/off
- `severity`: `warning` or `error`

## Library Usage

```python
from ipynb_linter import lint_notebook

result = lint_notebook("notebook.ipynb")
print(result.to_dict())
```
