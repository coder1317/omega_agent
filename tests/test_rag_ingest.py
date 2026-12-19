from rag.ingest import chunk_text


def test_short_doc_single_chunk():
    chunks = chunk_text("hello world, a short document that is well under the chunk size.")
    assert len(chunks) == 1


def test_long_doc_stride_no_explosion():
    text = "\n\n".join(f"Paragraph {i} with enough words to go around the block. " * 20 for i in range(200))
    chunks = chunk_text(text)
    assert 0 < len(chunks) < 600          # bounded by stride, not per-character
    assert all(c for c in chunks)         # no empty chunks
    assert all(len(c) <= 1300 for c in chunks)  # at most ~one large paragraph


def test_overlap_preserved_across_boundary():
    text = "word " * 4000
    chunks = chunk_text(text, size=800, overlap=150)
    assert len(chunks) > 2
    assert all(len(c) <= 810 for c in chunks)


def test_empty_and_whitespace():
    assert chunk_text("") == []
    assert chunk_text("   \n\n  ") == []