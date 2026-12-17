from app.core.config import Settings
from app.rag.retrieval import retriever
from app.rag.retrieval.retriever import _rerank, reciprocal_rank_fusion, retrieve_chunks
from app.schemas.retrieval import RetrievalFilters
from app.schemas.retrieval import RetrievedChunk


def test_rrf_boosts_an_item_ranked_by_both_retrievers() -> None:
    fused = reciprocal_rank_fusion([["vector-first", "shared"], ["shared", "bm25-second"]])

    assert [item_id for item_id, _ in fused] == ["shared", "vector-first", "bm25-second"]


def test_hybrid_search_scopes_vector_and_bm25_to_requesting_user(monkeypatch) -> None:
    rows = [
        {
            "id": "alice-1",
            "text": "Revenue was INR 100 crore in the annual report.",
            "metadata": {
                "user_id": "alice",
                "chunk_id": "alice-1",
                "document_id": "report-a",
                "filename": "alpha.pdf",
                "company": "Alpha",
                "reporting_year": 2025,
                "document_type": "annual_report",
                "page_number": 12,
            },
        },
        {
            "id": "bob-1",
            "text": "Confidential revenue was INR 900 crore in the annual report.",
            "metadata": {
                "user_id": "bob",
                "chunk_id": "bob-1",
                "document_id": "report-b",
                "filename": "beta.pdf",
                "company": "Beta",
                "reporting_year": 2025,
                "document_type": "annual_report",
                "page_number": 99,
            },
        },
    ]

    class Collection:
        get_where = None
        query_where = None

        def count(self):
            return len(rows)

        def get(self, *, where, include):
            self.get_where = where
            owner = where["$and"][0]["user_id"]
            matched = [row for row in rows if row["metadata"]["user_id"] == owner]
            return {
                "ids": [row["id"] for row in matched],
                "documents": [row["text"] for row in matched],
                "metadatas": [row["metadata"] for row in matched],
            }

        def query(self, *, query_embeddings, n_results, where, include):
            self.query_where = where
            owner = where["$and"][0]["user_id"]
            matched = [row for row in rows if row["metadata"]["user_id"] == owner]
            matched = matched[:n_results]
            return {
                "ids": [[row["id"] for row in matched]],
                "documents": [[row["text"] for row in matched]],
                "metadatas": [[row["metadata"] for row in matched]],
                "distances": [[0.2 for _ in matched]],
            }

    collection = Collection()
    monkeypatch.setattr(retriever, "get_chroma_collection", lambda settings: collection)

    class Embeddings:
        def embed_query(self, question):
            return [0.1, 0.2]

    monkeypatch.setattr(retriever, "create_embedding_model", lambda settings: Embeddings())
    settings = Settings(
        _env_file=None,
        jwt_secret_key="x" * 32,
        retrieval_mode="hybrid",
        reranker="none",
    )

    results = retrieve_chunks(
        "revenue",
        filters=RetrievalFilters(company="Alpha", reporting_year=2025),
        user_id="alice",
        top_k=5,
        settings=settings,
    )

    assert len(results) == 1
    assert results[0].chunk_id == "alice-1"
    assert results[0].retrieval_method == "hybrid"
    assert "bob-1" not in {result.chunk_id for result in results}
    assert collection.get_where["$and"][0] == {"user_id": "alice"}
    assert collection.query_where["$and"][0] == {"user_id": "alice"}


def test_vector_default_keeps_top_k_vector_query_without_bm25(monkeypatch) -> None:
    calls = {}

    class Collection:
        def count(self):
            return 3

        def query(self, **kwargs):
            calls.update(kwargs)
            return {
                "ids": [["chunk-1"]],
                "documents": [["Revenue is 100"]],
                "metadatas": [[{
                    "chunk_id": "chunk-1",
                    "document_id": "doc-1",
                    "filename": "report.pdf",
                    "company": "Example",
                    "document_type": "annual_report",
                    "page_number": 1,
                    "user_id": "alice",
                }]],
                "distances": [[0.2]],
            }

    collection = Collection()
    monkeypatch.setattr(retriever, "get_chroma_collection", lambda settings: collection)

    class Embeddings:
        def embed_query(self, question):
            return [0.1]

    monkeypatch.setattr(retriever, "create_embedding_model", lambda settings: Embeddings())
    settings = Settings(_env_file=None, jwt_secret_key="x" * 32)
    results = retrieve_chunks(
        "revenue",
        filters=RetrievalFilters(),
        user_id="alice",
        top_k=3,
        settings=settings,
    )

    assert results[0].retrieval_method == "vector"
    assert calls["n_results"] == 3
    assert "documents" in calls["include"]
    assert "where" not in calls or calls["where"] == {"user_id": "alice"}


def test_optional_reranker_orders_candidates_by_cross_encoder(monkeypatch) -> None:
    class MockReranker:
        def rerank(self, query, documents):
            assert query == "revenue"
            return [0.1, 0.9]

    monkeypatch.setattr(retriever, "_load_reranker", lambda model_name: MockReranker())
    chunks = [
        RetrievedChunk(chunk_id="a", document_id="d", filename="r.pdf", company="Co", document_type="annual_report", content="Revenue increased."),
        RetrievedChunk(chunk_id="b", document_id="d", filename="r.pdf", company="Co", document_type="annual_report", content="Revenue was 100 crore."),
    ]

    ranked = _rerank("revenue", chunks, "fake-cross-encoder")

    assert [chunk.chunk_id for chunk in ranked] == ["b", "a"]
