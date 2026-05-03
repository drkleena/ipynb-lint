const cp = require('node:child_process');
const path = require('node:path');
const vscode = require('vscode');

function isNotebookLintTarget(notebook) {
  return (
    notebook &&
    notebook.notebookType === 'jupyter-notebook' &&
    notebook.uri.scheme === 'file' &&
    notebook.uri.fsPath.endsWith('.ipynb')
  );
}

function getSeverity(kind) {
  const config = vscode.workspace.getConfiguration('ipynbDagLinter');
  const value = config.get(`severity.${kind}`, 'warning');
  switch (value) {
    case 'error':
      return vscode.DiagnosticSeverity.Error;
    case 'information':
      return vscode.DiagnosticSeverity.Information;
    case 'hint':
      return vscode.DiagnosticSeverity.Hint;
    case 'warning':
    default:
      return vscode.DiagnosticSeverity.Warning;
  }
}

function firstLineRange(cellDoc) {
  const line = 0;
  const length = cellDoc.lineCount > 0 ? cellDoc.lineAt(0).text.length : 1;
  return new vscode.Range(line, 0, line, Math.max(length, 1));
}

function runLinter(command, notebookPath, cwd) {
  return new Promise((resolve) => {
    const [bin, ...args] = command;
    const child = cp.spawn(bin, [...args, notebookPath], {
      cwd,
      stdio: ['ignore', 'pipe', 'pipe'],
      shell: false,
    });

    let stdout = '';
    let stderr = '';

    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString();
    });

    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString();
    });

    child.on('error', (error) => {
      resolve({ ok: false, error: error.message, stdout, stderr, code: -1 });
    });

    child.on('close', (code) => {
      if (code !== 0) {
        resolve({ ok: false, error: `Exited with code ${code}`, stdout, stderr, code });
        return;
      }
      try {
        const parsed = JSON.parse(stdout);
        resolve({ ok: true, result: parsed, stdout, stderr, code });
      } catch (error) {
        resolve({ ok: false, error: `Failed to parse JSON: ${error.message}`, stdout, stderr, code });
      }
    });
  });
}

function diagnosticsFromResult(notebook, result) {
  const diagnosticsByCellUri = new Map();

  const cells = result?.cells || {};
  const violations = result?.violations || {};
  const cycles = Array.isArray(violations.cycles) ? violations.cycles : [];
  const multipleDefinitions = Array.isArray(violations.multiple_definitions)
    ? violations.multiple_definitions
    : [];

  const idToIndex = new Map();
  for (const [cellId, cellInfo] of Object.entries(cells)) {
    if (typeof cellInfo?.index === 'number') {
      idToIndex.set(cellId, cellInfo.index);
    }
  }

  function addDiag(cellIndex, diag) {
    if (cellIndex < 0 || cellIndex >= notebook.cellCount) {
      return;
    }
    const cell = notebook.cellAt(cellIndex);
    const uriKey = cell.document.uri.toString();
    const list = diagnosticsByCellUri.get(uriKey) || [];
    list.push(diag);
    diagnosticsByCellUri.set(uriKey, list);
  }

  for (const violation of multipleDefinitions) {
    const name = violation?.name;
    const cellIds = Array.isArray(violation?.cells) ? violation.cells : [];
    const seen = [];

    for (const cellId of cellIds) {
      if (idToIndex.has(cellId)) {
        seen.push(idToIndex.get(cellId));
      }
    }

    for (const idx of seen) {
      const cell = notebook.cellAt(idx);
      const range = firstLineRange(cell.document);
      const message = `Multiple definition: '${name}' is also defined in cells ${seen
        .map((v) => v + 1)
        .join(', ')}.`;
      const diag = new vscode.Diagnostic(range, message, getSeverity('multipleDefinitions'));
      diag.source = 'ipynb-dag-linter';
      diag.code = 'multiple-definition';
      addDiag(idx, diag);
    }
  }

  for (const cycle of cycles) {
    const edges = Array.isArray(cycle?.edges_with_vars) ? cycle.edges_with_vars : [];
    const cycleCellIds = [];

    for (const edge of edges) {
      if (typeof edge?.parent === 'string') cycleCellIds.push(edge.parent);
      if (typeof edge?.child === 'string') cycleCellIds.push(edge.child);
    }

    const uniqueIndexes = [...new Set(cycleCellIds.map((id) => idToIndex.get(id)).filter((v) => Number.isInteger(v)))];

    const vars = [...new Set(edges.flatMap((edge) => (Array.isArray(edge?.variables) ? edge.variables : [])))];
    const varsPart = vars.length > 0 ? ` via ${vars.join(', ')}` : '';
    const message = `Dependency cycle detected across cells ${uniqueIndexes
      .map((v) => v + 1)
      .join(' -> ')}${varsPart}.`;

    for (const idx of uniqueIndexes) {
      const cell = notebook.cellAt(idx);
      const range = firstLineRange(cell.document);
      const diag = new vscode.Diagnostic(range, message, getSeverity('cycles'));
      diag.source = 'ipynb-dag-linter';
      diag.code = 'cycle';
      addDiag(idx, diag);
    }
  }

  const entries = [];
  for (const [cellUriKey, list] of diagnosticsByCellUri.entries()) {
    entries.push([vscode.Uri.parse(cellUriKey), list]);
  }

  return entries;
}

async function lintNotebook(notebook, diagnostics, output, sequence) {
  if (!isNotebookLintTarget(notebook)) {
    return;
  }

  const config = vscode.workspace.getConfiguration('ipynbDagLinter');
  const enabled = config.get('enabled', true);
  if (!enabled) {
    for (let i = 0; i < notebook.cellCount; i += 1) {
      diagnostics.delete(notebook.cellAt(i).document.uri);
    }
    return;
  }

  const command = config.get('command', ['uv', 'run', 'ipynb-lint']);
  if (!Array.isArray(command) || command.length === 0 || typeof command[0] !== 'string') {
    vscode.window.showWarningMessage('ipynb DAG Linter: invalid ipynbDagLinter.command setting.');
    return;
  }

  const currentSeq = (sequence.get(notebook.uri.toString()) || 0) + 1;
  sequence.set(notebook.uri.toString(), currentSeq);

  const notebookPath = notebook.uri.fsPath;
  const folder = vscode.workspace.getWorkspaceFolder(notebook.uri);
  const cwd = folder ? folder.uri.fsPath : path.dirname(notebookPath);

  const run = await runLinter(command, notebookPath, cwd);

  if (sequence.get(notebook.uri.toString()) !== currentSeq) {
    return;
  }

  for (let i = 0; i < notebook.cellCount; i += 1) {
    diagnostics.delete(notebook.cellAt(i).document.uri);
  }

  if (!run.ok) {
    output.appendLine(`[ipynb-dag-linter] failed on ${notebookPath}`);
    output.appendLine(`  reason: ${run.error}`);
    if (run.stderr) {
      output.appendLine(`  stderr: ${run.stderr.trim()}`);
    }
    return;
  }

  const entries = diagnosticsFromResult(notebook, run.result);
  if (entries.length > 0) {
    diagnostics.set(entries);
  }
}

function activate(context) {
  const diagnostics = vscode.languages.createDiagnosticCollection('ipynb-dag-linter');
  const output = vscode.window.createOutputChannel('ipynb-dag-linter');
  const sequence = new Map();

  context.subscriptions.push(diagnostics, output);

  async function maybeLintNotebook(notebook, reason) {
    if (!isNotebookLintTarget(notebook)) {
      return;
    }
    output.appendLine(`[ipynb-dag-linter] linting ${notebook.uri.fsPath} (${reason})`);
    await lintNotebook(notebook, diagnostics, output, sequence);
  }

  const runCmd = vscode.commands.registerCommand('ipynbDagLinter.run', async () => {
    const editor = vscode.window.activeNotebookEditor;
    if (!editor || !isNotebookLintTarget(editor.notebook)) {
      vscode.window.showInformationMessage('Open a Jupyter notebook (.ipynb) to run ipynb DAG Linter.');
      return;
    }
    await maybeLintNotebook(editor.notebook, 'manual');
  });

  const onOpen = vscode.workspace.onDidOpenNotebookDocument(async (notebook) => {
    const config = vscode.workspace.getConfiguration('ipynbDagLinter');
    if (config.get('runOnOpen', true)) {
      await maybeLintNotebook(notebook, 'open');
    }
  });

  const onSave = vscode.workspace.onDidSaveNotebookDocument(async (notebook) => {
    const config = vscode.workspace.getConfiguration('ipynbDagLinter');
    if (config.get('runOnSave', true)) {
      await maybeLintNotebook(notebook, 'save');
    }
  });

  const onClose = vscode.workspace.onDidCloseNotebookDocument((notebook) => {
    if (!isNotebookLintTarget(notebook)) {
      return;
    }
    for (let i = 0; i < notebook.cellCount; i += 1) {
      diagnostics.delete(notebook.cellAt(i).document.uri);
    }
    sequence.delete(notebook.uri.toString());
  });

  context.subscriptions.push(runCmd, onOpen, onSave, onClose);

  for (const notebook of vscode.workspace.notebookDocuments) {
    const config = vscode.workspace.getConfiguration('ipynbDagLinter');
    if (config.get('runOnOpen', true)) {
      void maybeLintNotebook(notebook, 'startup');
    }
  }
}

function deactivate() {}

module.exports = {
  activate,
  deactivate,
};
