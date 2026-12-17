import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator


QuestionType = Literal["fact", "table", "unanswerable"]
ExtractionField = Literal[
    "revenue",
    "operating_profit",
    "net_income",
    "operating_cash_flow",
    "total_debt",
]

QUESTION_COLUMNS = {
    "id",
    "question",
    "question_type",
    "company",
    "reporting_year",
    "expected_answer",
    "expected_pages",
    "source_filename",
    "notes",
}
EXTRACTION_COLUMNS = {"company", "year", "field", "value", "unit", "currency", "page"}


class EvalQuestion(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    question: str = Field(min_length=1, max_length=2000)
    question_type: QuestionType
    company: str | None = Field(default=None, min_length=1, max_length=200)
    reporting_year: int | None = Field(default=None, ge=1900, le=2100)
    expected_answer: str | None = Field(default=None, max_length=4000)
    expected_pages: list[int] = Field(default_factory=list)
    source_filename: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("id", mode="before")
    @classmethod
    def trim_id(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("question")
    @classmethod
    def trim_question(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("question must not be blank")
        return normalized

    @field_validator("expected_answer", "company", "source_filename", mode="before")
    @classmethod
    def trim_optional_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("expected_pages", mode="before")
    @classmethod
    def parse_pages(cls, value: object) -> object:
        if value is None or value == "":
            return []
        if isinstance(value, str):
            parts = value.split(";")
            if any(not item.strip() for item in parts):
                raise ValueError("expected_pages must be semicolon-separated positive page numbers")
            try:
                return [int(item.strip()) for item in parts]
            except ValueError as exc:
                raise ValueError("expected_pages must be semicolon-separated positive page numbers") from exc
        return value

    @model_validator(mode="after")
    def validate_labels(self) -> "EvalQuestion":
        if any(page < 1 for page in self.expected_pages):
            raise ValueError("expected_pages must contain positive page numbers")
        if self.question_type == "unanswerable":
            if self.expected_pages:
                raise ValueError("unanswerable questions must not have expected_pages")
        else:
            if not self.expected_answer:
                raise ValueError("answerable questions need an expected_answer")
            if not self.expected_pages:
                raise ValueError("answerable questions need at least one expected page")
            if not self.company or self.reporting_year is None or not self.source_filename:
                raise ValueError(
                    "answerable questions need company, reporting_year, and source_filename labels"
                )
        return self


class ExtractionLabel(BaseModel):
    """Extraction target that allows an explicitly blank (not disclosed) value."""

    company: str = Field(min_length=1, max_length=200)
    year: int = Field(ge=1900, le=2100)
    field: ExtractionField
    value: Decimal | None = None
    unit: str = ""
    currency: str = ""
    page: int | None = Field(default=None, ge=1)

    @field_validator("company", "unit", "currency", mode="before")
    @classmethod
    def trim_label_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("page", mode="before")
    @classmethod
    def parse_optional_page(cls, value: object) -> object:
        return None if value is None or value == "" else value

    @field_validator("value", mode="before")
    @classmethod
    def parse_optional_decimal(cls, value: object) -> object:
        if value is None or value == "":
            return None
        try:
            return Decimal(str(value).replace(",", ""))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("value must be a decimal number or blank") from exc

    @model_validator(mode="after")
    def validate_blank_label(self) -> "ExtractionLabel":
        if self.value is None:
            if self.page is not None:
                raise ValueError("blank extraction labels must not include a page")
        elif not self.unit or not self.currency or self.page is None:
            raise ValueError("labeled values need unit, currency, and page")
        return self


def _load_csv(path: Path, required_columns: set[str]) -> list[dict[str, str]]:
    try:
        handle = path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise ValueError(f"Cannot read evaluation dataset {path}: {exc}") from exc
    with handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"Evaluation dataset {path} is missing a CSV header")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError(f"Evaluation dataset {path} has duplicate column names")
        missing = required_columns - set(reader.fieldnames)
        if missing:
            raise ValueError(
                f"Evaluation dataset {path} is missing required columns: {', '.join(sorted(missing))}"
            )
        rows = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                if None not in row and all(value is None for value in row.values()):
                    continue
                raise ValueError(
                    f"Malformed CSV row at {path}:{reader.line_num}: "
                    "the number of values does not match the header"
                )
            if any((value or "").strip() for value in row.values()):
                rows.append(row)
        return rows


def load_questions(path: Path) -> list[EvalQuestion]:
    """Load hand-labeled question rows. Placeholder sample rows are rejected."""
    rows = _load_csv(path, QUESTION_COLUMNS)
    if not rows:
        raise ValueError(
            f"No labeled evaluation questions in {path}. Add questions labeled by a human; "
            "placeholder rows are not evaluation data."
        )
    questions: list[EvalQuestion] = []
    seen_ids: set[str] = set()
    for line_number, row in enumerate(rows, start=2):
        try:
            question = EvalQuestion.model_validate(row)
        except ValidationError as exc:
            raise ValueError(f"Invalid evaluation question at {path}:{line_number}: {exc}") from exc
        if question.id in seen_ids:
            raise ValueError(f"Duplicate question id {question.id!r} at {path}:{line_number}")
        if question.id.casefold().startswith("placeholder"):
            raise ValueError(f"Placeholder row cannot be evaluated at {path}:{line_number}")
        seen_ids.add(question.id)
        questions.append(question)
    return questions


def load_extraction_labels(path: Path) -> list[ExtractionLabel]:
    """Load manually verified extraction labels for a company and fiscal year."""
    rows = _load_csv(path, EXTRACTION_COLUMNS)
    if not rows:
        raise ValueError(
            f"No extraction labels in {path}. Add values verified against report pages; "
            "placeholder values are not evaluation data."
        )
    labels: list[ExtractionLabel] = []
    seen: set[tuple[str, int, str]] = set()
    for line_number, row in enumerate(rows, start=2):
        try:
            label = ExtractionLabel.model_validate(row)
        except ValidationError as exc:
            raise ValueError(f"Invalid extraction label at {path}:{line_number}: {exc}") from exc
        key = (label.company.casefold(), label.year, label.field)
        if key in seen:
            raise ValueError(
                f"Duplicate extraction label for {label.company} {label.year} {label.field} "
                f"at {path}:{line_number}"
            )
        seen.add(key)
        labels.append(label)
    return labels
