"""LangChain retriever adapter for Hina's persistent hybrid memory index."""

from __future__ import annotations

from typing import Any, Callable

from langchain_core.callbacks.manager import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import PrivateAttr


class PersistentMemoryRetriever(BaseRetriever):
    """Expose Hina's SQLite/FTS/embedding search through LangChain's retriever API."""

    k: int = 5
    _search_rows: Callable[[str, int], list[dict[str, Any]]] = PrivateAttr()

    def __init__(self, search_rows: Callable[[str, int], list[dict[str, Any]]], *, k: int = 5):
        super().__init__(k=max(1, int(k)))
        self._search_rows = search_rows

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> list[Document]:
        rows = self._search_rows(query, self.k)
        documents: list[Document] = []
        for row in rows:
            content = str(row.get("content") or row.get("user_text") or "").strip()
            if not content:
                continue
            # LangChain metadata is intentionally scalar so callbacks and future
            # vector-store adapters can serialize each document consistently.
            metadata = {
                key: value
                for key, value in row.items()
                if isinstance(value, (str, int, float, bool)) or value is None
            }
            documents.append(Document(page_content=content, metadata=metadata))
        return documents


def retrieve_rows(
    query: str,
    limit: int,
    search_rows: Callable[[str, int], list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Run a persistent hybrid search as a LangChain retriever and return its rows."""
    retriever = PersistentMemoryRetriever(search_rows, k=limit)
    documents = retriever.invoke(query, config={"run_name": "hina_persistent_memory_retrieval"})
    return [dict(document.metadata) for document in documents]
