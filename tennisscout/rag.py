"""RAG setup: uploads the knowledge base to an OpenAI vector store once and
reuses it across runs via a persisted store ID."""

from __future__ import annotations

from pathlib import Path

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"


def _vs_id_path(cache_dir: Path) -> Path:
    return cache_dir / "vector_store_id.txt"


def _load_vs_id(cache_dir: Path) -> str | None:
    path = _vs_id_path(cache_dir)
    if path.exists():
        vs_id = path.read_text(encoding="utf-8").strip()
        return vs_id or None
    return None


def _store_is_valid(client, vs_id: str) -> bool:
    try:
        store = client.vector_stores.retrieve(vs_id)
        return store.file_counts.completed > 0
    except Exception:
        return False


def _upload_docs(client, vs_id: str) -> int:
    count = 0
    for doc in sorted(KNOWLEDGE_DIR.glob("*.md")):
        with open(doc, "rb") as fh:
            client.vector_stores.files.upload_and_poll(vector_store_id=vs_id, file=fh)
        count += 1
    return count


def ensure_vector_store(client, cache_dir: Path) -> str | None:
    """Return a ready vector store ID, creating and populating one if needed.

    Returns None if setup fails — the agent then runs without file_search.
    """
    vs_id = _load_vs_id(cache_dir)
    if vs_id and _store_is_valid(client, vs_id):
        return vs_id

    try:
        store = client.vector_stores.create(name="TennisScout KB v3")
        uploaded = _upload_docs(client, store.id)
        if uploaded == 0:
            return None
        cache_dir.mkdir(parents=True, exist_ok=True)
        _vs_id_path(cache_dir).write_text(store.id, encoding="utf-8")
        return store.id
    except Exception:
        return None
