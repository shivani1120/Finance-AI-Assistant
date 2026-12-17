import json

from app.core.config import Settings
from eval import run_experiments


def test_experiment_runner_writes_comparison_table_from_runner_outputs(tmp_path, monkeypatch) -> None:
    config = tmp_path / "experiments.yaml"
    config.write_text(
        "dataset: questions.csv\nuser_id: owner-1\nseed: 7\nconfigurations:\n"
        "  - name: vector-test\n    retrieval_mode: vector\n    chunk_size: 1000\n    chunk_overlap: 150\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        run_experiments, "get_settings",
        lambda: Settings(_env_file=None, jwt_secret_key="x" * 32),
    )
    monkeypatch.setattr(
        run_experiments, "run_retrieval",
        lambda dataset, **kwargs: {
            "run_id": "retrieval-fixture",
            "summary": {
                "hit_rate_at_1": 0.5, "hit_rate_at_5": 1.0, "mrr": 0.75,
            },
        },
    )
    monkeypatch.setattr(
        run_experiments, "run_answer",
        lambda dataset, **kwargs: {
            "summary": {
                "judge_correct_rate": 0.8,
                "unanswerable_refusal_accuracy": 1.0,
            },
            "cases": [{"latency_ms": 10.0}, {"latency_ms": 30.0}],
        },
    )

    result = run_experiments.run(config, output_dir=tmp_path / "results")

    assert result[0]["p50_latency_ms"] == 20.0
    table = (tmp_path / "results" / "results.md").read_text(encoding="utf-8")
    assert "vector-test" in table
    assert (tmp_path / "results" / "experiments.json").is_file()
    raw = json.loads((tmp_path / "results" / "experiments.json").read_text(encoding="utf-8"))
    assert raw["seed"] == 7


def test_experiment_runner_rejects_unreplaced_user_placeholder(tmp_path) -> None:
    config = tmp_path / "experiments.yaml"
    config.write_text(
        "user_id: REPLACE_WITH_OWNER_USER_ID\nconfigurations:\n  - name: vector\n",
        encoding="utf-8",
    )

    try:
        run_experiments.run(config, output_dir=tmp_path / "results")
    except ValueError as exc:
        assert "Set user_id" in str(exc)
    else:
        raise AssertionError("placeholder owner user ID must be rejected")
