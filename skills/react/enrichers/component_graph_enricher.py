import logging
import re
from pathlib import Path
from core.graph.graph_models import Node, Edge, NodeType, EdgeType
from core.graph.graph_storage import GraphStorage
from skills.react.parser.component_parser import ReactComponent

logger = logging.getLogger(__name__)


class ComponentGraphEnricher:
    """Adds parent→child component edges to the symbol graph."""

    def __init__(self, storage: GraphStorage):
        self._store = storage

    def enrich(self, component: ReactComponent, source: str) -> None:
        comp_id = f"component:{component.file}:{component.name}"
        self._store.upsert_node(Node(
            id=comp_id,
            type=NodeType.COMPONENT,
            label=component.name,
            file=str(component.file),
            line=component.line,
        ))

        children = self._find_jsx_children(source, component.name)
        for child in children:
            child_id = f"component::{child}"
            self._store.upsert_node(Node(id=child_id, type=NodeType.COMPONENT, label=child))
            self._store.upsert_edge(Edge(from_id=comp_id, to_id=child_id, type=EdgeType.RENDERS))

    def _find_jsx_children(self, source: str, component_name: str) -> list[str]:
        jsx_tag_pattern = re.compile(r'<([A-Z][a-zA-Z0-9]*)\s*[/\s>]')
        return list({m.group(1) for m in jsx_tag_pattern.finditer(source)
                     if m.group(1) != component_name})
