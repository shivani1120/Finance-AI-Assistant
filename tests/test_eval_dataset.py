import pytest

from eval.dataset import load_extraction_labels, load_questions


QUESTION_HEADER = (
    "id,question,question_type,company,reporting_year,expected_answer,"
    "expected_pages,source_filename,notes\n"
)
EXTRACTION_HEADER = "company,year,field,value,unit,currency,page\n"


def test_question_loader_parses_semicolon_pages(tmp_path) -> None:
    path = tmp_path / "questions.csv"
    path.write_text(
        QUESTION_HEADER
        + 'Q1,"What did the report say?",fact,Example Co,2025,"Verified answer",112;113,report.pdf,checked\n',
        encoding="utf-8",
    )

    questions = load_questions(path)

    assert len(questions) == 1
    assert questions[0].expected_pages == [112, 113]
    assert questions[0].reporting_year == 2025


def test_question_loader_rejects_malformed_pages_with_location(tmp_path) -> None:
    path = tmp_path / "questions.csv"
    path.write_text(
        QUESTION_HEADER
        + 'Q1,"What did the report say?",fact,Example Co,2025,"Verified answer",page 112,report.pdf,checked\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError) as error:
        load_questions(path)
    assert "questions.csv:2" in str(error.value)
    assert "expected_pages" in str(error.value)


def test_question_loader_rejects_placeholder_rows(tmp_path) -> None:
    path = tmp_path / "questions.sample.csv"
    path.write_text(
        QUESTION_HEADER
        + 'PLACEHOLDER_FACT,"PLACEHOLDER: question",fact,Example Co,2025,"Answer",112,report.pdf,template\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Placeholder row cannot be evaluated"):
        load_questions(path)


def test_question_loader_fails_clearly_for_unlabeled_dataset(tmp_path) -> None:
    path = tmp_path / "questions.csv"
    path.write_text(QUESTION_HEADER, encoding="utf-8")

    with pytest.raises(ValueError, match="No labeled evaluation questions"):
        load_questions(path)


def test_question_loader_rejects_csv_rows_with_extra_columns(tmp_path) -> None:
    path = tmp_path / "questions.csv"
    path.write_text(QUESTION_HEADER + "Q1,question,fact,,,,,,,extra\n", encoding="utf-8")

    with pytest.raises(ValueError, match="number of values does not match the header"):
        load_questions(path)


def test_extraction_loader_parses_decimal_and_rejects_duplicate_fields(tmp_path) -> None:
    path = tmp_path / "extraction.csv"
    # CSV quoting is required for a value with a comma in the thousands group.
    path.write_text(
        EXTRACTION_HEADER + 'Example Co,2025,revenue,"1,234.50",crore,INR,112\n',
        encoding="utf-8",
    )
    labels = load_extraction_labels(path)
    assert str(labels[0].value) == "1234.50"

    path.write_text(
        EXTRACTION_HEADER
        + 'Example Co,2025,revenue,"1,234.50",crore,INR,112\n'
        + 'Example Co,2025,revenue,"1,234.50",crore,INR,113\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate extraction label"):
        load_extraction_labels(path)


def test_extraction_loader_requires_real_labels(tmp_path) -> None:
    path = tmp_path / "extraction_labels.csv"
    path.write_text(EXTRACTION_HEADER, encoding="utf-8")

    with pytest.raises(ValueError, match="No extraction labels"):
        load_extraction_labels(path)


def test_extraction_loader_accepts_explicit_blank_value_label(tmp_path) -> None:
    path = tmp_path / "extraction_labels.csv"
    path.write_text(EXTRACTION_HEADER + "Example Co,2025,total_debt,,,,\n", encoding="utf-8")

    labels = load_extraction_labels(path)

    assert labels[0].value is None
    assert labels[0].page is None
