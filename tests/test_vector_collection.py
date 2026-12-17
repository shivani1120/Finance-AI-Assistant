from app.core.config import Settings
from app.rag.ingestion.vector_store import collection_name_for_settings


def test_default_settings_keep_existing_collection_name() -> None:
    settings = Settings(_env_file=None, jwt_secret_key="x" * 32)

    assert collection_name_for_settings(settings) == "finance_documents"


def test_changed_chunk_configs_use_distinct_named_collections() -> None:
    settings = Settings(_env_file=None, jwt_secret_key="x" * 32)
    small = settings.model_copy(update={"chunk_size": 500, "chunk_overlap": 100})
    larger_overlap = settings.model_copy(update={"chunk_size": 500, "chunk_overlap": 120})

    first_name = collection_name_for_settings(small)
    second_name = collection_name_for_settings(larger_overlap)

    assert first_name != second_name
    assert "_c500_o100" in first_name
    assert "_c500_o120" in second_name
    assert len(first_name) <= 63


def test_top_k_environment_name_is_supported(monkeypatch) -> None:
    monkeypatch.setenv("TOP_K", "7")

    settings = Settings(_env_file=None, jwt_secret_key="x" * 32)

    assert settings.retrieval_top_k == 7


def test_legacy_retrieval_top_k_environment_name_is_still_supported(monkeypatch) -> None:
    monkeypatch.delenv("TOP_K", raising=False)
    monkeypatch.setenv("RETRIEVAL_TOP_K", "6")

    settings = Settings(_env_file=None, jwt_secret_key="x" * 32)

    assert settings.retrieval_top_k == 6


def test_embedding_model_experiments_get_separate_collections() -> None:
    settings = Settings(_env_file=None, jwt_secret_key="x" * 32)
    alternative = settings.model_copy(update={"embedding_model": "sentence-transformers/all-MiniLM-L6-v2"})

    assert collection_name_for_settings(settings) != collection_name_for_settings(alternative)
