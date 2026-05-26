import logging
from .query_models import ContextItem

logger = logging.getLogger(__name__)


class SemanticRetriever:
    """
    Embedding-based fuzzy search. Last resort when exact lookups fail.
    Falls back gracefully when chromadb is not installed.
    """

    def __init__(self, vector_db_path: str):
        self._path = vector_db_path
        self._client = None
        self._collection = None
        self._ready = False

    def initialize(self) -> None:
        try:
            import chromadb
            self._client = chromadb.PersistentClient(path=self._path)
            self._collection = self._client.get_or_create_collection(
                "symbols",
                metadata={"hnsw:space": "cosine"},
            )
            self._ready = True
            logger.info("semantic retriever: chromadb ready")
        except ImportError:
            logger.info("semantic retriever: chromadb not installed, semantic search disabled")

    def index(self, symbol_id: str, text: str, meta: dict) -> None:
        if not self._ready:
            return
        try:
            self._collection.upsert(
                ids=[symbol_id],
                documents=[text],
                metadatas=[{k: str(v) for k, v in meta.items()}],
            )
        except Exception as e:
            logger.debug(f"semantic index error: {e}")

    def search(self, query: str, top_k: int = 5) -> list[ContextItem]:
        if not self._ready:
            return []
        try:
            results = self._collection.query(query_texts=[query], n_results=top_k)
            items = []
            for i, doc_id in enumerate(results["ids"][0]):
                meta = results["metadatas"][0][i] if results["metadatas"] else {}
                items.append(ContextItem(
                    type="semantic",
                    label=f"semantic:{doc_id}",
                    content={"id": doc_id, "meta": meta, "distance": results["distances"][0][i]},
                    token_estimate=80,
                ))
            return items
        except Exception as e:
            logger.debug(f"semantic search error: {e}")
            return []
