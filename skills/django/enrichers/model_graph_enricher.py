import logging
from core.graph.graph_models import Node, Edge, NodeType, EdgeType
from core.graph.graph_storage import GraphStorage
from skills.django.parser.model_parser import DjangoModel

logger = logging.getLogger(__name__)


class ModelGraphEnricher:
    """Adds model inheritance and FK relationship edges to the symbol graph."""

    def __init__(self, storage: GraphStorage):
        self._store = storage

    def enrich(self, model: DjangoModel) -> None:
        model_id = f"model:{model.file}:{model.name}"
        self._store.upsert_node(Node(
            id=model_id,
            type=NodeType.CLASS,
            label=model.name,
            file=str(model.file),
            line=model.line,
            meta={"kind": "django_model", "db_table": model.meta_options.get("db_table", "")},
        ))

        for base in model.bases:
            if "Model" in base:
                continue
            base_id = f"model::{base}"
            self._store.upsert_node(Node(id=base_id, type=NodeType.CLASS, label=base))
            self._store.upsert_edge(Edge(from_id=model_id, to_id=base_id, type=EdgeType.INHERITS))

        for rel in model.relationships:
            target_id = f"model::{rel.to_model}"
            self._store.upsert_node(Node(id=target_id, type=NodeType.CLASS, label=rel.to_model))
            edge_meta = {"field_name": rel.name, "relation": rel.relation_type,
                         "on_delete": rel.kwargs.get("on_delete", "")}
            self._store.upsert_edge(Edge(
                from_id=model_id,
                to_id=target_id,
                type=EdgeType.DEPENDS_ON,
                meta=edge_meta,
            ))
            logger.debug(f"[django] {model.name}.{rel.name} → {rel.to_model} ({rel.relation_type})")
