from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class NodeType(str, Enum):
    CLASS = "class"
    METHOD = "method"
    FUNCTION = "function"
    FILE = "file"
    MODULE = "module"
    URL = "url"
    COMPONENT = "component"


class EdgeType(str, Enum):
    CALLS = "calls"
    INHERITS = "inherits"
    IMPORTS = "imports"
    CONTAINS = "contains"
    DEPENDS_ON = "depends_on"
    EXPOSES = "exposes"
    RENDERS = "renders"


@dataclass
class Node:
    id: str
    type: NodeType
    label: str
    file: str = ""
    line: int = 0
    meta: dict = field(default_factory=dict)


@dataclass
class Edge:
    from_id: str
    to_id: str
    type: EdgeType
    meta: dict = field(default_factory=dict)


@dataclass
class GraphQuery:
    node_id: str
    depth: int = 2
    edge_types: list[EdgeType] = field(default_factory=list)
    direction: str = "both"  # "in", "out", "both"


@dataclass
class GraphResult:
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    root_id: str = ""

    def to_dict(self) -> dict:
        return {
            "root": self.root_id,
            "nodes": [
                {
                    "id": n.id,
                    "type": n.type.value if hasattr(n.type, "value") else n.type,
                    "label": n.label,
                    "file": n.file,
                    "line": n.line,
                }
                for n in self.nodes
            ],
            "edges": [
                {
                    "from": e.from_id,
                    "to": e.to_id,
                    "type": e.type.value if hasattr(e.type, "value") else e.type,
                }
                for e in self.edges
            ],
        }
