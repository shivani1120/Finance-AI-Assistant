from types import SimpleNamespace

from app.core.config import Settings
from app.rag.generation import answer_generator
from app.rag.prompts.finance_rag import SYSTEM_PROMPT
from app.services import financial_analysis
from eval.run_answer_eval import _citation_support
from eval.run_extraction_eval import _unit_scale


def test_answer_generation_passes_refusal_instruction_to_mock_llm(monkeypatch) -> None:
    captured = {}

    class MockLLM:
        def invoke(self, messages):
            captured["system"] = messages[0].content
            return SimpleNamespace(content="The reports do not provide enough information to answer.")

    monkeypatch.setattr(answer_generator, "create_chat_model", lambda settings: MockLLM())
    answer = answer_generator.generate_grounded_answer(
        "Question without evidence?", "financial_fact", "No relevant evidence.",
        Settings(_env_file=None, jwt_secret_key="x" * 32),
    )

    assert "do not contain enough evidence" in SYSTEM_PROMPT
    assert "do not contain enough evidence" in captured["system"]
    assert "not provide enough information" in answer


def test_extraction_accepts_only_quote_on_labeled_page(monkeypatch) -> None:
    class MockLLM:
        def invoke(self, messages):
            return SimpleNamespace(content=(
                '{"revenue":{"value":100,"unit":"INR crore",'
                '"quote":"Revenue from operations was INR 100 crore.","page_number":12},'
                '"operating_profit":null,"net_income":null,"operating_cash_flow":null,"total_debt":null}'
            ))

    monkeypatch.setattr(financial_analysis, "create_chat_model", lambda settings: MockLLM())
    chunks = [{
        "id": "chunk-12", "text": "Revenue from operations was INR 100 crore.",
        "metadata": {"page_number": 12},
    }]
    extracted = financial_analysis._extract_metrics(
        chunks, Settings(_env_file=None, jwt_secret_key="x" * 32)
    )

    assert extracted.revenue is not None
    assert extracted.revenue.value == 100
    assert extracted.revenue.page_number == 12


def test_citation_support_checks_expected_figure_and_term() -> None:
    source = SimpleNamespace(source_id="S1", chunk_id="chunk-12", page_number=12)
    chunk = SimpleNamespace(chunk_id="chunk-12", content="Revenue was INR 100 crore.")
    result = _citation_support("Revenue was INR 100 crore [S1]", [source], [chunk], "Revenue INR 100 crore")

    assert result["citation_ids_valid"] is True
    assert result["citation_supports_expected_answer"] is True


def test_citation_support_fails_when_figure_is_missing() -> None:
    source = SimpleNamespace(source_id="S1", chunk_id="chunk-12", page_number=12)
    chunk = SimpleNamespace(chunk_id="chunk-12", content="Revenue was INR 80 crore.")
    result = _citation_support("Revenue was INR 80 crore [S1]", [source], [chunk], "Revenue INR 100 crore")

    assert result["citation_supports_expected_answer"] is False


def test_extraction_unit_scale_can_be_labeled_separately_from_currency() -> None:
    assert _unit_scale("INR crore") == _unit_scale("crore")
