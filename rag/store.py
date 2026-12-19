"""
RAGStore — persistent embedding index over private documents.

Embeddings come from Ollama (Config.EMBED_MODEL, e.g. nomic-embed-text);
store is ChromaDB with cosine distance. Lazy-imported so the CLI starts
fast even if chromadb isn't installed.
"""

import hashlib
from pathlib import Path
from typing import Any

from config import Config
from core.engine import OllamaEngine
from core.logger import get_logger

log = get_logger("rag")


class RAGStore:
    def __init__(self, engine: OllamaEngine, path: Path | None = None, collection: str = "omega"):
        self.engine = engine
        self.path = Path(path or Config.rag_dir())
        self._client = None
        self._collection = None
        self._collection_name = collection

    def _ensure(self):
        if self._collection is not None:
            return self._collection
        import chromadb

        self.path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(self.path))
        self._collection = self._client.get_or_create_collection(
            self._collection_name, metadata={"hnsw:space": "cosine"}
        )
        return self._collection

    def add(self, doc_id: str, text: str, metadata: dict[str, Any] | None = None) -> None:
        self.add_many([(doc_id, text, metadata)])

    def add_many(self, items: list[tuple[str, str, dict[str, Any] | None]]) -> None:
        if not items:
            return
        col = self._ensure()
        ids = [i[0] for i in items]
        docs = [i[1] for i in items]
        metas = [i[2] or {} for i in items]
        embeddings = self.engine.embed(docs)
        col.upsert(
            ids=ids,
            documents=docs,
            metadatas=metas,
            embeddings=embeddings,
        )
        log.info("indexed %d chunks", len(items))

    def query(self, query: str, k: int = 4) -> list[dict]:
        col = self._ensure()
        try:
            embedding = self.engine.embed([query])[0]
        except Exception as e:
            log.warning("embedding query failed: %s", e)
            return []
        try:
            res = col.query(query_embeddings=[embedding], n_results=k)
        except Exception as e:
            log.warning("chroma query failed: %s", e)
            return []
        out = []
        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        for i in range(len(ids)):
            out.append({
                "id": ids[i],
                "text": docs[i] if i < len(docs) else "",
                "metadata": metas[i] if i < len(metas) else {},
                "distance": dists[i] if i < len(dists) else None,
            })
        return out

    def count(self) -> int:
        col = self._ensure()
        return col.count()