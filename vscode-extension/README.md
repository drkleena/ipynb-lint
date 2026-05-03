# ipynb DAG Linter VS Code Extension

This extension runs your existing `ipynb-lint` CLI and publishes diagnostics for Jupyter notebook cells.

It is designed to coexist with Ruff and other linters: each tool contributes its own diagnostics source in VS Code.

## Requirements

- VS Code with the Jupyter extension installed
- `ipynb-lint` available in the environment used by the extension command

## Settings

- `ipynbDagLinter.enabled` (default: `true`)
- `ipynbDagLinter.command` (default: `["uv", "run", "ipynb-lint"]`)
- `ipynbDagLinter.runOnOpen` (default: `true`)
- `ipynbDagLinter.runOnSave` (default: `true`)
- `ipynbDagLinter.severity.cycles` (default: `error`)
- `ipynbDagLinter.severity.multipleDefinitions` (default: `warning`)

## Local Development

1. Open `vscode-extension` in VS Code.
2. Press `F5` to launch an Extension Development Host.
3. Open a `.ipynb` file in the new window.
4. Save the notebook to trigger linting, or run command:
   - `ipynb DAG Linter: Run on Active Notebook`

## Package as VSIX

```bash
cd vscode-extension
npm i -D @vscode/vsce
npx vsce package
```

Then install with VS Code:

```bash
code --install-extension ipynb-dag-linter-0.0.1.vsix
```

## Install in Windsurf

Install from the app UI:

1. Open Command Palette.
2. Run `Extensions: Install from VSIX`.
3. Pick `ipynb-dag-linter-0.0.1.vsix`.

Or install via CLI:

```bash
"/Applications/Windsurf.app/Contents/Resources/app/bin/windsurf" --install-extension "/absolute/path/to/ipynb-dag-linter-0.0.1.vsix"
```

If `zsh: command not found: windsurf`, add a symlink once:

```bash
ln -sf "/Applications/Windsurf.app/Contents/Resources/app/bin/windsurf" /usr/local/bin/windsurf
```

Then verify:

```bash
windsurf --version
```
