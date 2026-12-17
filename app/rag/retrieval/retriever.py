import math
import re
from collections import Counter
from functools import lru_cache
from typing import Any

from app.core.config import Settings
from app.rag.ingestion.embeddings import EmbeddingConfigurationError, create_embedding_model
from app.rag.ingestion.vector_store import get_chroma_collection
from app.schemas.retrieval import RetrievalFilters, RetrievedChunk


class RetrievalServiceError(RuntimeError):
    """Raised when the configured retrieval dependencies cannot complete a search."""


def _where_for_user(user_id: str, filters: RetrievalFilters) -> dict[str, Any]:
    where = filters.to_chroma_where()
    ownership = {"user_id": user_id}
    if where and "$and" in where:
        return {"$and": [ownership, *where["$and"]]}
    if where:
        return {"$and": [ownership, where]}
    return ownership


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:[.,][0-9]+)?", text.casefold())


def reciprocal_rank_fusion(
    ranked_lists: list[list[str]], *, rrf_k: int = 60
) -> list[tuple[str, float]]:
    """Fuse ranked IDs using 1 / (rrf_k + rank), with deterministic tie ordering."""
    if rrf_k < 1:
        raise ValueError("rrf_k must be at least 1")
    scores: dict[str, float] = {}
    first_seen: dict[str, int] = {}
    order = 0
    for ranked_ids in ranked_lists:
        for rank, item_id in enumerate(ranked_ids, start=1):
            if item_id not in first_seen:
                first_seen[item_id] = order
                order += 1
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (rrf_k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], first_seen[item[0]]))


def _raw_candidates(collection, where: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result = collection.get(where=where, include=["documents", "metadatas"])
    ids = result.get("ids") or []
    documents = result.get("documents") or []
    metadatas = result.get("metadatas") or []
    candidates: dict[str, dict[str, Any]] = {}
    for chunk_id, content, metadata in zip(ids, documents, metadatas, strict=False):
        if content is None or metadata is None:
            continue
        candidates[str(chunk_id)] = {
            "content": content,
            "metadata": metadata,
            "distance": None,
            "similarity_score": None,
        }
    return candidates


def _vector_candidates(
    collection,
    *,
    query_embedding: list[float],
    where: dict[str, Any],
    limit: int,
) -> dict[str, dict[str, Any]]:
    if limit <= 0:
        return {}
    result = collection.query(
        query_embeddings=[query_embedding],
        n_results=limit,
        where=where,
        include=["documents", "metadatas", "distances"],
    )
    ids = (result.get("ids") or [[]])[0] or []
    documents = (result.get("documents") or [[]])[0] or []
    metadatas = (result.get("metadatas") or [[]])[0] or []
    distances = (result.get("distances") or [[]])[0] or []
    candidates: dict[str, dict[str, Any]] = {}
    for chunk_id, content, metadata, distance in zip(
        ids, documents, metadatas, distances, strict=False
    ):
        if content is None or metadata is None or distance is None:
            continue
        numeric_distance = float(distance)
        candidates[str(chunk_id)] = {
            "content": content,
            "metadata": metadata,
            "distance": numeric_distance,
            "similarity_score": 1.0 - numeric_distance,
        }
    return candidates


def _bm25_ranked_ids(
    question: str,
    candidates: dict[str, dict[str, Any]],
    *,
    limit: int,
) -> list[str]:
    if not candidates or limit <= 0:
        return []
    ids = list(candidates)
    tokenized_corpus = [_tokenize(candidates[chunk_id]["content"]) for chunk_id in ids]
    query_tokens = _tokenize(question)
    if not query_tokens:
        return []
    # BM25Okapi-style scoring keeps this lexical retriever dependency-free.
    term_frequencies = [Counter(document) for document in tokenized_corpus]
    document_frequency = Counter(
        term for document in tokenized_corpus for term in set(document)
    )
    corpus_size = len(tokenized_corpus)
    average_length = sum(map(len, tokenized_corpus)) / max(corpus_size, 1)
    k1, b = 1.5, 0.75
    scores = []
    for tokens, frequencies in zip(tokenized_corpus, term_frequencies, strict=True):
        score = 0.0
        for term in set(query_tokens):
            frequency = frequencies[term]
            if frequency == 0:
                continue
            df = document_frequency[term]
            inverse_document_frequency = math.log(
                1 + (corpus_size - df + 0.5) / (df + 0.5)
            )
            length_normalization = k1 * (
                1 - b + b * len(tokens) / max(average_length, 1)
            )
            score += inverse_document_frequency * (
                frequency * (k1 + 1) / (frequency + length_normalization)
            )
        scores.append(score)
    ranked = sorted(range(len(ids)), key=lambda index: (-float(scores[index]), index))
    return [ids[index] for index in ranked if scores[index] > 0][:limit]


@lru_cache(maxsize=2)
def _load_reranker(model_name: str):
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    return TextCrossEncoder(model_name=model_name)


def _rerank(question: str, candidates: list[RetrievedChunk], model_name: str) -> list[RetrievedChunk]:
    if not candidates:
        return []
    reranker = _load_reranker(model_name)
    scores = list(reranker.rerank(question, [candidate.content for candidate in candidates]))
    if len(scores) != len(candidates):
        raise RetrievalServiceError("Reranker returned a different number of scores than candidates")
    ranked = sorted(zip(candidates, scores, strict=True), key=lambda item: float(item[1]), reverse=True)
    return [candidate for candidate, _ in ranked]


def _to_retrieved_chunk(
    chunk_id: str,
    candidate: dict[str, Any],
    *,
    retrieval_method: str,
) -> RetrievedChunk:
    metadata = candidate["metadata"]
    return RetrievedChunk(
        chunk_id=str(metadata.get("chunk_id", chunk_id)),
        document_id=str(metadata.get("document_id", "")),
        filename=str(metadata.get("filename", "")),
        company=str(metadata.get("company", "")),
        reporting_year=metadata.get("reporting_year"),
        document_type=str(metadata.get("document_type", "other")),
        page_number=metadata.get("page_number"),
        content=candidate["content"],
        distance=candidate["distance"],
        similarity_score=candidate["similarity_score"],
        retrieval_method=retrieval_method,
    )


def retrieve_chunks(
    question: str,
    *,
    filters: RetrievalFilters,
    user_id: str,
    top_k: int,
    settings: Settings,
) -> list[RetrievedChunk]:
    """Retrieve the user's chunks by vector or RRF-fused vector/BM25 ranks."""
    try:
        collection = get_chroma_collection(settings)
        if collection.count() == 0:
            return []

        where = _where_for_user(user_id, filters)
        use_hybrid = settings.retrieval_mode == "hybrid"
        rerank_enabled = settings.reranker.strip().casefold() != "none"
        candidate_limit = (
            max(top_k, settings.rerank_top_n)
            if rerank_enabled
            else max(top_k * 3, top_k) if use_hybrid else top_k
        )

        # BM25 runs only over Chroma rows already scoped by user_id and request filters.
        if use_hybrid or rerank_enabled:
            corpus = _raw_candidates(collection, where)
            candidate_limit = min(candidate_limit, len(corpus))
            if not corpus:
                return []
        else:
            corpus = {}

        query_embedding = create_embedding_model(settings).embed_query(question)
        vector_map = _vector_candidates(
            collection,
            query_embedding=query_embedding,
            where=where,
            limit=candidate_limit,
        )

        if use_hybrid:
            bm25_ids = _bm25_ranked_ids(question, corpus, limit=candidate_limit)
            fused = reciprocal_rank_fusion(
                [list(vector_map), bm25_ids],
                rrf_k=settings.rrf_k,
            )
            merged = dict(corpus)
            merged.update(vector_map)
            ranked_candidates = [
                _to_retrieved_chunk(chunk_id, merged[chunk_id], retrieval_method="hybrid")
                for chunk_id, _ in fused
                if chunk_id in merged
            ]
        else:
            ranked_candidates = [
                _to_retrieved_chunk(chunk_id, candidate, retrieval_method="vector")
                for chunk_id, candidate in vector_map.items()
            ]

        if rerank_enabled:
            ranked_candidates = _rerank(
                question,
                ranked_candidates[: settings.rerank_top_n],
                settings.reranker,
            )
        return ranked_candidates[:top_k]
    except (EmbeddingConfigurationError, RetrievalServiceError):
        raise
    except Exception as exc:
        raise RetrievalServiceError("Retrieval could not be completed") from exc
