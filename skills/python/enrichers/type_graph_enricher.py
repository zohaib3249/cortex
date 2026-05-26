import ast
import logging
from pathlib import Path
from core.graph.graph_models import Node, Edge, NodeType, EdgeType
from core.graph.graph_storage import GraphStorage

logger = logging.getLogger(__name__)


class TypeGraphEnricher:
    """Adds type relationship edges to the symbol graph."""

    def __init__(self, storage: GraphStorage):
        self._store = storage

    def enrich(self, tree: ast.Module, file: Path) -> None:
        from skills.python.parser.type_parser import TypeParser
        parser = TypeParser()
        annotations, typed_dicts = parser.parse(tree, file)

        for ann in annotations:
            if not ann.type_str or ann.type_str in ("None", "Any", "str", "int", "bool", "float", "bytes"):
                continue
            type_node_id = f"type:{ann.type_str}"
            self._store.upsert_node(Node(
                id=type_node_id,
                type=NodeType.CLASS,
                label=ann.type_str,
                file="",
            ))
            sym_node_id = f"symbol:{file}:{ann.symbol}"
            self._store.upsert_node(Node(
                id=sym_node_id,
                type=NodeType.FUNCTION,
                label=ann.symbol,
                file=str(file),
            ))
            self._store.upsert_edge(Edge(
                from_id=sym_node_id,
                to_id=type_node_id,
                type=EdgeType.DEPENDS_ON,
                meta={"context": ann.context},
            ))

        for td in typed_dicts:
            td_id = f"class:{file}:{td.name}"
            self._store.upsert_node(Node(
                id=td_id,
                type=NodeType.CLASS,
                label=td.name,
                file=str(file),
                line=td.line,
            ))
