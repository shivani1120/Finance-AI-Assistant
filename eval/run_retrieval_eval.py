import argparse
import json
import platform
import sys
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter

from app.core.config import Settings, get_settings
from app.rag.retrieval.retriever import retrieve_chunks
from app.schemas.retrieval import RetrievalFilters
from eval.dataset import load_questions
from eval.metrics import aggregate_retrieval_metrics, retrieval_case_metrics, retrieval_markdown


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def run(dataset_path: Path, *, user_id: str, top_k: int, output_dir: Path, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    if top_k < 10:
        raise ValueError("--top-k must be at least 10 to calculate hit rate@10")
    if top_k > settings.retrieval_max_top_k:
        raise ValueError(
            f"--top-k cannot exceed RETRIEVAL_MAX_TOP_K ({settings.retrieval_max_top_k})"
        )
    questions = load_questions(dataset_path)
    case_results: list[dict] = []
    for question in questions:
        filters = RetrievalFilters(
            company=question.company,
            reporting_year=question.reporting_year,
        )
        started = perf_counter()
        chunks = retrieve_chunks(
            question.question,
            filters=filters,
            user_id=user_id,
            top_k=top_k,
            settings=settings,
        )
        latency_ms = (perf_counter() - started) * 1000
        results = [
            {
                "document_id": chunk.document_id,
                "filename": chunk.filename,
                "page_number": chunk.page_number,
                "chunk_id": chunk.chunk_id,
            }
            for chunk in chunks
        ]
        scores = retrieval_case_metrics(results, question)
        case_results.append(
            {
                "id": question.id,
                "question_type": question.question_type,
                "question": question.question,
                "expected_filename": question.source_filename,
                "expected_pages": question.expected_pages,
                "retrieved": results,
                **scores,
                "latency_ms": latency_ms,
            }
        )

    run_id = datetime.now(timezone.utc).strftime("retrieval-%Y%m%dT%H%M%SZ")
    report = {
        "run_id": run_id,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset": str(dataset_path),
        "dataset_question_count": len(questions),
        "user_id": user_id,
        "top_k": top_k,
        "configuration": {
            "retrieval_mode": settings.retrieval_mode,
            "reranker": settings.reranker,
            "rerank_top_n": settings.rerank_top_n,
            "embedding_provider": settings.embedding_provider,
            "embedding_model": settings.embedding_model,
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap,
        },
        "runtime": {
            "python": platform.python_version(),
            "fastembed": _package_version("fastembed"),
            "chromadb_client": _package_version("chromadb-client"),
        },
        "notes": [
            "Unanswerable questions are excluded from hit-rate and MRR metrics.",
            "Hit rate requires both the expected report filename and an expected page among the top k results.",
            "Latency is averaged across all evaluated questions, including unanswerable questions.",
            "No benchmark result is created until this command is run against a non-empty, manually labeled dataset.",
        ],
        "summary": aggregate_retrieval_metrics(case_results),
        "cases": case_results,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{run_id}.json"
    markdown_path = output_dir / f"{run_id}.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    markdown_path.write_text(retrieval_markdown(report), encoding="utf-8")
    print(json.dumps({"json": str(json_path), "markdown": str(markdown_path), "summary": report["summary"]}, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate labeled financial-document retrieval")
    parser.add_argument("--dataset", type=Path, default=Path("eval/questions.csv"))
    parser.add_argument("--user-id", required=True, help="User ID that owns the labeled reports")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--output-dir", type=Path, default=Path("eval/results"))
    args = parser.parse_args()
    try:
        run(args.dataset, user_id=args.user_id, top_k=args.top_k, output_dir=args.output_dir)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
