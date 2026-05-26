from .graph_models import EdgeType
from .graph_storage import GraphStorage


class CircularDetector:
    """Detects circular dependencies in the dependency graph."""

    def __init__(self, storage: GraphStorage):
        self._store = storage

    def find_cycles(self) -> list[list[str]]:
        import_edges = [e for e in self._store.all_edges() if e.type == EdgeType.IMPORTS]
        adjacency: dict[str, set[str]] = {}
        for edge in import_edges:
            adjacency.setdefault(edge.from_id, set()).add(edge.to_id)

        cycles: list[list[str]] = []
        visited: set[str] = set()
        stack: set[str] = set()

        def dfs(node: str, path: list[str]) -> None:
            visited.add(node)
            stack.add(node)
            path.append(node)

            for neighbor in adjacency.get(node, set()):
                if neighbor not in visited:
                    dfs(neighbor, path)
                elif neighbor in stack:
                    cycle_start = path.index(neighbor)
                    cycles.append(path[cycle_start:] + [neighbor])

            path.pop()
            stack.discard(node)

        for node_id in adjacency:
            if node_id not in visited:
                dfs(node_id, [])

        return cycles

    def has_cycle(self, from_file: str, to_file: str) -> bool:
        """Quick check: would adding from→to create a cycle?"""
        visited: set[str] = set()
        import_edges = [e for e in self._store.all_edges() if e.type == EdgeType.IMPORTS]
        adjacency: dict[str, set[str]] = {}
        for edge in import_edges:
            adjacency.setdefault(edge.from_id, set()).add(edge.to_id)

        adjacency.setdefault(f"file:{from_file}", set()).add(f"file:{to_file}")

        def reachable(start: str, target: str) -> bool:
            if start in visited:
                return False
            visited.add(start)
            if start == target:
                return True
            return any(reachable(n, target) for n in adjacency.get(start, set()))

        return reachable(f"file:{to_file}", f"file:{from_file}")
