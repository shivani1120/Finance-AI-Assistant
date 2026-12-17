from eval.dataset import EvalQuestion
from eval.metrics import aggregate_retrieval_metrics, retrieval_case_metrics


def _question() -> EvalQuestion:
    return EvalQuestion(
        id="Q1",
        question="What is the labeled value?",
        question_type="fact",
        company="Example Co",
        reporting_year=2025,
        expected_answer="INR 100 crore",
        expected_pages=[112, 113],
        source_filename="example-report.pdf",
    )


def test_hit_rates_and_mrr_use_document_and_page() -> None:
    results = [
        {"filename": "other-report.pdf", "page_number": 112},
        {"filename": "example-report.pdf", "page_number": 111},
        {"filename": "example-report.pdf", "page_number": 113},
        {"filename": "example-report.pdf", "page_number": 114},
        {"filename": "example-report.pdf", "page_number": 112},
    ]

    scores = retrieval_case_metrics(results, _question())

    assert scores["hit_rate_at_1"] == 0.0
    assert scores["hit_rate_at_3"] == 1.0
    assert scores["hit_rate_at_5"] == 1.0
    assert scores["hit_rate_at_10"] == 1.0
    assert scores["mrr"] == 1 / 3


def test_unanswerable_questions_are_excluded_from_quality_metrics() -> None:
    rows = [
        {"question_type": "fact", "hit_rate_at_1": 1.0, "hit_rate_at_3": 1.0, "hit_rate_at_5": 1.0, "hit_rate_at_10": 1.0, "mrr": 1.0, "latency_ms": 10.0},
        {"question_type": "unanswerable", "hit_rate_at_1": None, "hit_rate_at_3": None, "hit_rate_at_5": None, "hit_rate_at_10": None, "mrr": None, "latency_ms": 30.0},
    ]

    summary = aggregate_retrieval_metrics(rows)

    assert summary["answerable_question_count"] == 1
    assert summary["hit_rate_at_1"] == 1.0
    assert summary["mrr"] == 1.0
    assert summary["average_latency_ms"] == 20.0
    assert summary["latency_question_count"] == 2
