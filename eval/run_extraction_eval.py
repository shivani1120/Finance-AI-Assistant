"""Evaluate report comparison extraction against manually labeled report fields."""

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from app.core.config import get_settings
from app.services.financial_analysis import _canonical_unit, _currency_code, _extract_metrics, _read_user_chunks
from eval.dataset import load_extraction_labels


def _unit_scale(unit: str) -> str:
    canonical = _canonical_unit(unit)
    without_currency = re.sub(
        r"\b(?:inr|usd|eur|gbp|jpy|cny|rmb|us\$|euro|yen|yuan|pound sterling)\b|[₹€£¥]",
        " ", canonical,
        flags=re.IGNORECASE,
    )
    return " ".join(without_currency.split())


def run(dataset: Path, *, user_id: str, output: Path, relative_tolerance: Decimal = Decimal("0.01")) -> dict:
    labels = load_extraction_labels(dataset)
    settings = get_settings()
    chunks = _read_user_chunks(user_id, settings)
    grouped: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for chunk in chunks:
        metadata = chunk["metadata"]
        year = metadata.get("reporting_year")
        if year is not None:
            grouped[(str(metadata.get("company", "")).casefold(), int(year))].append(chunk)

    extracted: dict[tuple[str, int], object] = {}
    for company_year in {(label.company.casefold(), label.year) for label in labels}:
        report_chunks = grouped.get(company_year, [])
        if report_chunks:
            documents = {chunk["metadata"].get("document_id") for chunk in report_chunks}
            if len(documents) > 1:
                company, year = company_year
                raise ValueError(
                    f"Multiple reports match {company} {year}; the extraction label format "
                    "cannot distinguish them. Keep one report per company and year for evaluation."
                )
            extracted[company_year] = _extract_metrics(report_chunks, settings)

    results = []
    per_field: dict[str, list[dict]] = defaultdict(list)
    for label in labels:
        key = (label.company.casefold(), label.year)
        metrics = extracted.get(key)
        prediction = getattr(metrics, label.field, None) if metrics else None
        report_chunks = grouped.get(key, [])
        evidence_chunk = next((chunk for chunk in report_chunks if prediction and chunk["metadata"].get("page_number") == prediction.page_number), None)
        quote_supported = bool(
            prediction and evidence_chunk and " ".join(prediction.quote.casefold().split())
            in " ".join(evidence_chunk["text"].casefold().split())
        )
        if label.value is None:
            status = "blank_correct" if prediction is None else "wrong_confident_value"
            accurate = label.value is None and prediction is None
            value_matches = prediction is None
        elif prediction is None:
            status = "blank"
            accurate = False
            value_matches = False
        else:
            predicted_value = Decimal(str(prediction.value))
            allowed = max(abs(label.value) * relative_tolerance, Decimal("0.00000001"))
            units_match = _unit_scale(prediction.unit) == _unit_scale(label.unit)
            expected_currency = _currency_code(label.currency)
            predicted_currency = _currency_code(prediction.unit)
            currency_matches = (
                expected_currency == predicted_currency
                if expected_currency else label.currency.casefold() in prediction.unit.casefold()
            )
            value_matches = abs(predicted_value - label.value) <= allowed and units_match and currency_matches
            status = "correct" if value_matches else "wrong_confident_value"
            accurate = value_matches
        row = {
            "company": label.company, "year": label.year, "field": label.field,
            "expected_value": str(label.value) if label.value is not None else None,
            "predicted_value": prediction.value if prediction else None,
            "expected_unit": label.unit or None,
            "predicted_unit": prediction.unit if prediction else None,
            "expected_page": label.page,
            "predicted_page": prediction.page_number if prediction else None,
            "quote_page_supported": quote_supported,
            "value_matches_with_tolerance": value_matches,
            "evidence_page_matches": bool(prediction and prediction.page_number == label.page),
            "status": status, "accurate": accurate,
        }
        results.append(row)
        per_field[label.field].append(row)

    field_summary = {}
    for field, rows in sorted(per_field.items()):
        nonblank = [row for row in rows if row["expected_value"] is not None]
        predicted_rows = [row for row in rows if row["predicted_value"] is not None]
        field_summary[field] = {
            "label_count": len(rows),
            "accuracy": sum(row["accurate"] for row in nonblank) / len(nonblank) if nonblank else None,
            "blank_rate": sum(row["status"] == "blank" for row in nonblank) / len(nonblank) if nonblank else None,
            "wrong_confident_count": sum(row["status"] == "wrong_confident_value" for row in rows),
            "quote_page_supported_rate": sum(row["quote_page_supported"] for row in predicted_rows) / len(predicted_rows) if predicted_rows else None,
        }
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "tolerance": {"type": "relative", "fraction": str(relative_tolerance), "description": f"Absolute value difference <= {relative_tolerance} of the expected value; expected page and quote must also match."},
        "summary": {"label_count": len(labels), "per_field": field_summary, "blank_count": sum(row["status"] == "blank" for row in results), "wrong_confident_count": sum(row["status"] == "wrong_confident_value" for row in results)},
        "cases": results,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("eval/extraction_labels.csv"))
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--output", type=Path, default=Path("eval/results/extraction_eval.json"))
    parser.add_argument("--relative-tolerance", type=Decimal, default=Decimal("0.01"))
    args = parser.parse_args()
    if args.relative_tolerance < 0:
        parser.error("--relative-tolerance must be non-negative")
    report = run(args.dataset, user_id=args.user_id, output=args.output, relative_tolerance=args.relative_tolerance)
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
