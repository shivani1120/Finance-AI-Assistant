from collections.abc import Iterable
from pathlib import PurePath

from eval.dataset import EvalQuestion


HIT_CUTOFFS = (1, 3, 5, 10)


def _same_document(filename: str, expected_filename: str | None) -> bool:
    if not expected_filename:
        return False
    return PurePath(filename.replace("\\", "/")).name.casefold() == PurePath(
        expected_filename.replace("\\", "/")
    ).name.casefold()


def is_relevant_result(
    filename: str,
    page_number: int | None,
    *,
    expected_filename: str | None,
    expected_pages: set[int],
) -> bool:
    return (
        _same_document(filename, expected_filename)
        and page_number is not None
        and page_number in expected_pages
    )


def retrieval_case_metrics(
    results: list[dict], question: EvalQuestion, *, max_k: int = 10
) -> dict[str, float | int | None]:
    """Score a ranked result list against the manually labeled document and pages."""
    if question.question_type == "unanswerable":
        return {**{f"hit_rate_at_{k}": None for k in HIT_CUTOFFS}, "mrr": None, "first_relevant_rank": None}

    relevant_ranks = [
        rank
        for rank, result in enumerate(results[:max_k], start=1)
        if is_relevant_result(
            str(result.get("filename", "")),
            result.get("page_number"),
            expected_filename=question.source_filename,
            expected_pages=set(question.expected_pages),
        )
    ]
    first_rank = relevant_ranks[0] if relevant_ranks else None
    scores: dict[str, float | int | None] = {
        f"hit_rate_at_{k}": float(any(rank <= k for rank in relevant_ranks))
        for k in HIT_CUTOFFS
    }
    scores["mrr"] = 1.0 / first_rank if first_rank else 0.0
    scores["first_relevant_rank"] = first_rank
    return scores


def aggregate_retrieval_metrics(case_results: list[dict]) -> dict[str, float | int | None]:
    """Aggregate hit rate and MRR over answerable rows, and latency over all rows."""
    answerable = [
        row for row in case_results if row.get("question_type") != "unanswerable"
    ]
    summary: dict[str, float | int | None] = {"answerable_question_count": len(answerable)}
    for metric in [*(f"hit_rate_at_{k}" for k in HIT_CUTOFFS), "mrr"]:
        values = [float(row[metric]) for row in answerable if row.get(metric) is not None]
        summary[metric] = sum(values) / len(values) if values else None
    latencies = [float(row["latency_ms"]) for row in case_results if row.get("latency_ms") is not None]
    summary["average_latency_ms"] = sum(latencies) / len(latencies) if latencies else None
    summary["latency_question_count"] = len(latencies)
    return summary


def retrieval_markdown(report: dict) -> str:
    summary = report["summary"]
    columns = ["hit_rate_at_1", "hit_rate_at_3", "hit_rate_at_5", "hit_rate_at_10", "mrr", "average_latency_ms"]
    header = "| Run | " + " | ".join(columns) + " |"
    separator = "| --- | " + " | ".join("---:" for _ in columns) + " |"
    values = [summary.get(key) for key in columns]
    formatted = ["not measured" if value is None else f"{value:.4f}" for value in values]
    row = f"| {report.get('run_id', 'run')} | " + " | ".join(formatted) + " |"
    note = (
        "Hit rate and MRR use only answerable, manually labeled questions and require both the expected "
        "source filename and one expected page. Average latency includes all evaluated questions."
    )
    return "\n".join([header, separator, row, "", note, ""])
