"""Run chat answer evaluation over manually labeled questions (invokes the configured LLM)."""

import argparse
import csv
import json
import platform
import random
import re
from importlib.metadata import PackageNotFoundError, version
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.config import Settings, get_settings
from app.graph.workflow import build_rag_graph
from app.rag.generation.llm_factory import create_chat_model
from app.schemas.retrieval import RetrievalFilters
from eval.dataset import load_questions

ABSTENTION_MARKERS = (
    "could not find relevant information",
    "do not provide enough information",
    "not enough information",
    "could not produce an answer with citations",
    "could not safely verify",
)
JUDGE_PROMPT = """You are a strict evaluator of answers to questions about financial reports.
Compare the answer only with the reference answer. Return exactly one JSON object:
{"label":"correct|partially_correct|incorrect","reason":"brief reason"}.
Correct requires all key facts and figures to agree. Partially correct means some key
facts agree but important information is missing. Incorrect includes unsupported or
contradictory key facts. Citations alone do not make an answer correct."""


def _response_text(response) -> str:
    if isinstance(response.content, str):
        return response.content.strip()
    return "\n".join(
        block["text"] for block in response.content
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
    ).strip()


def _citation_support(answer: str, sources: list, chunks: list[dict], expected: str | None) -> dict:
    source_by_id = {source.source_id.upper(): source for source in sources}
    chunk_by_id = {chunk.chunk_id: chunk for chunk in chunks}
    cited_ids = {item.upper() for item in re.findall(r"\[(S\d+)\]", answer, re.I)}
    valid_ids = cited_ids & set(source_by_id)
    expected_numbers = set(re.findall(r"(?<!\w)-?\d[\d,]*(?:\.\d+)?", expected or ""))
    expected_terms = {
        token for token in re.findall(r"[a-zA-Z]{4,}", expected or "")
        if token.casefold() not in {"crore", "million", "billion", "reported"}
    }
    supported: set[str] = set()
    for source_id in valid_ids:
        source = source_by_id[source_id]
        chunk = chunk_by_id.get(source.chunk_id)
        text = chunk.content if chunk else ""
        normalized_numbers = {number.replace(",", "") for number in re.findall(r"(?<!\w)-?\d[\d,]*(?:\.\d+)?", text)}
        normalized_terms = {token.casefold() for token in re.findall(r"[a-zA-Z]{4,}", text)}
        has_number_support = not expected_numbers or bool(
            {number.replace(",", "") for number in expected_numbers} & normalized_numbers
        )
        has_term_support = not expected_terms or bool(
            {term.casefold() for term in expected_terms} & normalized_terms
        )
        if has_number_support and has_term_support:
            supported.add(source_id)
    return {
        "cited_source_count": len(cited_ids),
        "valid_citation_ids": sorted(valid_ids),
        "citation_ids_valid": cited_ids <= set(source_by_id),
        "citation_supports_expected_answer": bool(supported) if expected else None,
        "supporting_citation_ids": sorted(supported),
    }


def _judge(answer: str, expected: str, question: str, settings) -> dict:
    model = create_chat_model(settings)
    response = model.invoke([
        SystemMessage(content=JUDGE_PROMPT),
        HumanMessage(content=f"Question: {question}\nReference answer: {expected}\nSystem answer: {answer}"),
    ])
    match = re.search(r"\{.*\}", _response_text(response), re.S)
    if not match:
        return {"label": "judge_error", "reason": "Judge returned malformed JSON"}
    try:
        result = json.loads(match.group())
    except json.JSONDecodeError:
        return {"label": "judge_error", "reason": "Judge returned malformed JSON"}
    label = result.get("label") if isinstance(result, dict) else None
    if label not in {"correct", "partially_correct", "incorrect"}:
        return {"label": "judge_error", "reason": "Judge returned an unsupported label"}
    return {"label": label, "reason": str(result.get("reason", ""))}


def _existing_manual_labels(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8", newline="") as handle:
        return {
            row["id"]: {
                "manual_label": row.get("manual_label", "").strip(),
                "manual_notes": row.get("manual_notes", "").strip(),
            }
            for row in csv.DictReader(handle) if row.get("id")
        }


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def run(dataset: Path, *, user_id: str, output_dir: Path, seed: int = 42, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    questions = load_questions(dataset)
    graph = build_rag_graph(settings)
    rows = []
    for item in questions:
        started = perf_counter()
        result = graph.invoke({
            "question": item.question,
            "user_id": user_id,
            "filters": RetrievalFilters(company=item.company, reporting_year=item.reporting_year),
            "top_k": settings.retrieval_top_k,
            "retrieved_chunks": [], "context": "", "answer": "", "sources": [],
            "validation_result": "valid",
        })
        latency_ms = (perf_counter() - started) * 1000
        answer = result["answer"]
        abstained = not result.get("sources") or any(
            marker in answer.casefold() for marker in ABSTENTION_MARKERS
        )
        case = {
            "id": item.id, "question_type": item.question_type, "question": item.question,
            "expected_answer": item.expected_answer, "answer": answer,
            "cited_pages": sorted({s.page_number for s in result.get("sources", []) if s.page_number is not None}),
            "latency_ms": latency_ms, "abstained": abstained,
            "citation_check": _citation_support(
                answer, result.get("sources", []), result.get("retrieved_chunks", []), item.expected_answer
            ),
        }
        if item.question_type == "unanswerable":
            case["judge"] = None
        elif item.expected_answer:
            case["judge"] = _judge(answer, item.expected_answer, item.question, settings)
        rows.append(case)

    answerable = [row for row in rows if row["question_type"] != "unanswerable"]
    judged = [row for row in answerable if row.get("judge", {}).get("label") in {"correct", "partially_correct", "incorrect"}]
    unanswerable = [row for row in rows if row["question_type"] == "unanswerable"]
    rng = random.Random(seed)
    review_sample = rng.sample(judged, k=min(20, len(judged)))
    now = datetime.now(timezone.utc)
    output_dir.mkdir(parents=True, exist_ok=True)
    review_path = output_dir / "manual_review.csv"
    existing_manual = _existing_manual_labels(review_path)
    valid_manual_labels = {"correct", "partially_correct", "incorrect"}
    reviewed_rows = [
        row for row in review_sample
        if existing_manual.get(row["id"], {}).get("manual_label") in valid_manual_labels
    ]
    manual_agreement = (
        sum(existing_manual[row["id"]]["manual_label"] == row["judge"]["label"] for row in reviewed_rows) / len(reviewed_rows)
        if reviewed_rows else None
    )
    with review_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "question", "expected_answer", "answer", "judge_label", "judge_reason", "manual_label", "manual_notes"])
        writer.writeheader()
        for row in review_sample:
            prior_review = existing_manual.get(row["id"], {})
            writer.writerow({"id": row["id"], "question": row["question"], "expected_answer": row["expected_answer"], "answer": row["answer"], "judge_label": row["judge"]["label"], "judge_reason": row["judge"]["reason"], "manual_label": prior_review.get("manual_label", ""), "manual_notes": prior_review.get("manual_notes", "")})

    correct_labels = [row["judge"]["label"] for row in judged]
    support_rows = [row for row in answerable if row["citation_check"]["citation_supports_expected_answer"] is not None]
    report = {
        "generated_at_utc": now.isoformat(), "seed": seed,
        "configuration": {
            "llm_provider": settings.llm_provider, "llm_model": settings.llm_model,
            "retrieval_mode": settings.retrieval_mode, "reranker": settings.reranker,
            "rerank_top_n": settings.rerank_top_n, "rrf_k": settings.rrf_k,
            "embedding_provider": settings.embedding_provider,
            "embedding_model": settings.embedding_model,
            "chunk_size": settings.chunk_size, "chunk_overlap": settings.chunk_overlap,
        },
        "runtime": {
            "python": platform.python_version(),
            "langgraph": _package_version("langgraph"),
            "fastembed": _package_version("fastembed"),
        },
        "summary": {
            "answer_count": len(answerable),
            "judge_correct_rate": correct_labels.count("correct") / len(correct_labels) if correct_labels else None,
            "judge_partial_rate": correct_labels.count("partially_correct") / len(correct_labels) if correct_labels else None,
            "judge_incorrect_rate": correct_labels.count("incorrect") / len(correct_labels) if correct_labels else None,
            "citation_support_rate": sum(row["citation_check"]["citation_supports_expected_answer"] for row in support_rows) / len(support_rows) if support_rows else None,
            "unanswerable_count": len(unanswerable),
            "unanswerable_refusal_accuracy": sum(row["abstained"] for row in unanswerable) / len(unanswerable) if unanswerable else None,
            "average_latency_ms": sum(row["latency_ms"] for row in rows) / len(rows) if rows else None,
            "manual_review_sample_count": len(review_sample),
            "manual_review_agreement": manual_agreement,
            "manual_review_agreement_count": len(reviewed_rows),
        },
        "cases": rows,
    }
    (output_dir / "answer_eval.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("eval/questions.csv"))
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("eval/results/answer"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    report = run(args.dataset, user_id=args.user_id, output_dir=args.output_dir, seed=args.seed)
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
