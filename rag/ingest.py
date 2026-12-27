"""
RAG ingestion — chunk text files (md/txt/pdf), index them, and build a
retrieval-augmented context block for grounded answers.
"""

import hashlib
import re
from pathlib import Path

from core.logger import get_logger
from tools.file_io import in_vault

log = get_logger("rag_ingest")

CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
_EXTS = {".md", ".txt", ".rst"}


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return []
    if overlap >= size:
        overlap = size // 2
    stride = max(size - overlap, 1)
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind("\n\n", start + size // 2, end + size // 2)
            if boundary > start + size // 3:
                end = boundary
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start += stride
    return [c for c in chunks if c]


def ingest_text(store, source: str, text: str) -> int:
    chunks = chunk_text(text)
    if not chunks:
        return 0
    items = []
    digest = hashlib.sha1(source.encode()).hexdigest()[:10]
    for i, c in enumerate(chunks):
        items.append((f"{digest}:{i}", c, {"source": source, "chunk": i}))
    store.add_many(items)
    log.info("ingested %d chunks from %s", len(chunks), source)
    return len(chunks)


def ingest_file(store, path: Path) -> int:
    if path.suffix.lower() not in _EXTS or in_vault(path.resolve()):
        return 0
    try:
        text = path.read_text(errors="replace")
    except OSError as e:
        log.warning("skipping %s: %s", path, e)
        return 0
    return ingest_text(store, str(path), text)


def ingest_directory(store, directory: Path, extensions: set[str] | None = None) -> int:
    exts = extensions or _EXTS
    total = 0
    if not directory.exists():
        return 0
    for path in directory.rglob("*"):
        if path.is_file() and path.suffix.lower() in exts:
            total += ingest_file(store, path)
    return total


def retrieval_context(store, query: str, k: int = 4) -> tuple[str, list[str]]:
    results = store.query(query, k=k)
    if not results:
        return "", []
    blocks = []
    names = []
    for r in results:
        src = (r.get("metadata") or {}).get("source", "unknown")
        # Older indexes can contain vault paths from before ingestion was restricted.
        try:
            if not isinstance(src, str) or in_vault(Path(src).expanduser().resolve()):
                continue
        except (OSError, ValueError, RuntimeError):
            continue
        names.append(src)
        blocks.append(f"## From: {src}\n{r.get('text', '')[:1200]}")
    return "\n\n".join(blocks), names