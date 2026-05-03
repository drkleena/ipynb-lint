from __future__ import annotations

import argparse
import json
from pathlib import Path

from ipynb_linter.lint import lint_notebook


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="ipynb-lint",
        description=(
            "Build a notebook dependency graph and report DAG violations "
            "(cycles and multiple definitions)."
        ),
    )
    parser.add_argument("notebook", help="Path to a .ipynb notebook")
    parser.add_argument(
        "--rules-config",
        default=None,
        help=(
            "Path to rule configuration JSON file "
            "(enable/disable rules and set warning/error severity). "
            "If omitted, lint_rules.json is used when present."
        ),
    )
    parser.add_argument(
        "--indent",
        type=int,
        default=2,
        help="JSON indentation level (default: 2)",
    )

    args = parser.parse_args()
    rules_config_path = args.rules_config
    if rules_config_path is None and Path("lint_rules.json").exists():
        rules_config_path = "lint_rules.json"

    result = lint_notebook(
        args.notebook,
        rules_config_path=rules_config_path,
    )
    print(json.dumps(result.to_dict(), indent=args.indent, sort_keys=True))


if __name__ == "__main__":
    main()
