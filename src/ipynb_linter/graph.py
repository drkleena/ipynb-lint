from __future__ import annotations

from collections import deque

from ipynb_linter.models import CellData


class DirectedGraph:
    def __init__(self) -> None:
        self.cells: dict[str, CellData] = {}
        self.parents: dict[str, set[str]] = {}
        self.children: dict[str, set[str]] = {}
        self.definitions: dict[str, set[str]] = {}
        self.cycles: set[tuple[tuple[str, str], ...]] = set()

    def register_cell(self, cell: CellData) -> None:
        if cell.cell_id in self.cells:
            self.delete_cell(cell.cell_id)

        self.cells[cell.cell_id] = cell
        self.parents[cell.cell_id] = set()
        self.children[cell.cell_id] = set()

        for name in cell.defs:
            self.definitions.setdefault(name, set()).add(cell.cell_id)

        parents, children = self._compute_edges_for_cell(cell)
        for parent in parents:
            self._add_edge(parent, cell.cell_id)
            self._track_cycle_for_edge(parent, cell.cell_id)

        for child in children:
            self._add_edge(cell.cell_id, child)
            self._track_cycle_for_edge(cell.cell_id, child)

    def delete_cell(self, cell_id: str) -> None:
        if cell_id not in self.cells:
            return

        cell = self.cells[cell_id]
        for name in cell.defs:
            definers = self.definitions.get(name)
            if definers is None:
                continue
            definers.discard(cell_id)
            if not definers:
                del self.definitions[name]

        broken_edges = [(p, cell_id) for p in self.parents[cell_id]] + [
            (cell_id, c) for c in self.children[cell_id]
        ]
        for edge in broken_edges:
            self._remove_cycles_with_edge(edge)

        for parent in self.parents[cell_id]:
            self.children[parent].discard(cell_id)
        for child in self.children[cell_id]:
            self.parents[child].discard(cell_id)

        del self.parents[cell_id]
        del self.children[cell_id]
        del self.cells[cell_id]

    def _compute_edges_for_cell(self, cell: CellData) -> tuple[set[str], set[str]]:
        parents: set[str] = set()
        children: set[str] = set()

        for name in cell.defs:
            referring = self.get_referring_cells(name) - {cell.cell_id}
            children.update(referring)

        for name in cell.refs:
            definers = self.definitions.get(name, set()) - {cell.cell_id}
            parents.update(definers)

            deleting_cells = {
                cid
                for cid in self.get_referring_cells(name)
                if name in self.cells[cid].deleted_refs
            } - {cell.cell_id}
            children.update(deleting_cells)

        for name in cell.deleted_refs:
            parents.update(self.get_referring_cells(name) - {cell.cell_id})

        return parents, children

    def get_referring_cells(self, name: str) -> set[str]:
        return {cid for cid, cell in self.cells.items() if name in cell.refs}

    def _add_edge(self, parent: str, child: str) -> None:
        self.children[parent].add(child)
        self.parents[child].add(parent)

    def _remove_cycles_with_edge(self, edge: tuple[str, str]) -> None:
        to_remove = [cycle for cycle in self.cycles if edge in cycle]
        for cycle in to_remove:
            self.cycles.discard(cycle)

    def _track_cycle_for_edge(self, parent: str, child: str) -> None:
        path = self.get_path(child, parent)
        if path:
            cycle = tuple([(parent, child)] + path)
            self.cycles.add(cycle)

    def get_path(self, source: str, target: str) -> list[tuple[str, str]]:
        if source == target:
            return []

        queue: deque[tuple[str, list[tuple[str, str]]]] = deque([(source, [])])
        visited = {source}

        while queue:
            node, path = queue.popleft()
            for child in self.children.get(node, set()):
                if child in visited:
                    continue
                next_path = path + [(node, child)]
                if child == target:
                    return next_path
                visited.add(child)
                queue.append((child, next_path))

        return []

    def ancestors(self, cell_id: str) -> set[str]:
        return self._transitive(cell_id, use_children=False)

    def descendants(self, cell_id: str) -> set[str]:
        return self._transitive(cell_id, use_children=True)

    def _transitive(self, root: str, use_children: bool) -> set[str]:
        result: set[str] = set()
        queue = deque([root])
        seen = {root}

        while queue:
            current = queue.popleft()
            neighbors = self.children[current] if use_children else self.parents[current]
            for nxt in neighbors:
                if nxt in seen:
                    continue
                seen.add(nxt)
                result.add(nxt)
                queue.append(nxt)

        return result
