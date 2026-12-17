import hashlib
import re

from langchain_core.documents import Document

from app.core.config import Settings
from app.rag.ingestion.embeddings import create_embedding_model


def collection_name_for_settings(settings: Settings) -> str:
    """Keep the existing default collection; isolate all non-default vector configs."""
    is_legacy_default = (
        settings.embedding_provider.strip().lower() == "fastembed"
        and settings.embedding_model == "BAAI/bge-small-en-v1.5"
        and settings.chunk_size == 1000
        and settings.chunk_overlap == 150
    )
    if is_legacy_default:
        return settings.chroma_collection

    model_id = f"{settings.embedding_provider}_{settings.embedding_model}".lower()
    model_slug = re.sub(
        r"[^a-z0-9]+",
        "_",
        model_id,
    ).strip("_")
    model_hash = hashlib.sha1(model_id.encode("utf-8")).hexdigest()[:6]
    suffix = f"_{model_slug[:18]}_{model_hash}_c{settings.chunk_size}_o{settings.chunk_overlap}"
    base = re.sub(r"[^a-zA-Z0-9_-]+", "_", settings.chroma_collection).strip("_- ")
    max_base_length = max(3, 63 - len(suffix))
    name = f"{base[:max_base_length]}{suffix}"
    return name[:63].rstrip("_-.")


def get_chroma_collection(settings: Settings):
    """Return the configured remote Chroma collection."""
    import chromadb

    client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
    return client.get_or_create_collection(
        name=collection_name_for_settings(settings),
        metadata={"hnsw:space": "cosine"},
    )


def store_chunks(chunks: list[Document], settings: Settings) -> None:
    """Embed chunks and persist vectors and metadata in the Chroma server."""
    embedding_model = create_embedding_model(settings)
    vectors = embedding_model.embed_documents([chunk.page_content for chunk in chunks])

    collection = get_chroma_collection(settings)
    collection.add(
        ids=[str(chunk.id) for chunk in chunks],
        documents=[chunk.page_content for chunk in chunks],
        embeddings=vectors,
        metadatas=[chunk.metadata for chunk in chunks],
    )
