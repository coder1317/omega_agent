"""Read-only retrieval from a user-selected Obsidian notes folder."""

import os
import re
from pathlib import Path

from rag.ingest import chunk_text

_WORDS = re.compile(r"[^\W_]{3,}", re.UNICODE)
_COMMON_WORDS = set(
    ("about and are can could did does for from had has have how into our should "
     "that the their this was were what when where which who why will with would you your").split()
)
_MAX_NOTE_BYTES = 128 * 1024


def _terms(text: str) -> set[str]:
    return set(_WORDS.findall(text.casefold())) - _COMMON_WORDS


def note_context(root: Path, question: str, limit: int = 4) -> tuple[str, list[str]]:
    terms = _terms(question)
    if not terms:
        return "", []

    matches = []
    for directory, subdirs, files in os.walk(root):
        subdirs[:] = [name for name in subdirs if not name.startswith(".")]
        for filename in files:
            path = Path(directory) / filename
            if filename.startswith(".") or path.suffix.lower() != ".md" or path.is_symlink() or not path.is_file():
                continue
            try:
                with path.open("rb") as note:
                    text = note.read(_MAX_NOTE_BYTES).decode("utf-8", errors="replace")
            except OSError:
                continue
            name = path.relative_to(root).as_posix()
            title_score = len(terms & _terms(path.stem))
            for chunk in chunk_text(text):
                score = title_score * 2 + len(terms & _terms(chunk))
                if score:
                    matches.append((score, name, chunk))

    matches.sort(key=lambda item: (-item[0], item[1]))
    names = []
    blocks = []
    for _, name, chunk in matches[:limit]:
        if name not in names:
            names.append(name)
        blocks.append(f"[{names.index(name) + 1}] {name}\n{chunk}")
    return "\n\n".join(blocks), names
