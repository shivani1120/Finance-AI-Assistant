"""Run configured retrieval and answer experiments and write comparable results."""

import argparse
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

import yaml

from app.core.config import get_settings
from eval.run_answer_eval import run as run_answer
from eval.run_retrieval_eval import run as run_retrieval


def run(config_path: Path, *, output_dir: Path) -> list[dict]:
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or not isinstance(config.get("configurations"), list):
        raise ValueError("Experiment YAML must contain a configurations list")
    if not config["configurations"]:
        raise ValueError("Experiment YAML must define at least one configuration")
    dataset = Path(config.get("dataset", "eval/questions.csv"))
    user_id = str(config.get("user_id", "")).strip()
    if not user_id or user_id.startswith("REPLACE_"):
        raise ValueError("Set user_id in the experiment YAML to the owner of the labeled reports")
    base = get_settings()
    reports = []
    for item in config["configurations"]:
        if not isinstance(item, dict) or not item.get("name"):
            raise ValueError("Each experiment configuration needs a name")
        allowed = {key: value for key, value in item.items() if key in {
            "retrieval_mode", "reranker", "rerank_top_n", "rrf_k", "chunk_size", "chunk_overlap", "retrieval_top_k"
        }}
        settings = type(base).model_validate({**base.model_dump(), **allowed})
        # Chroma names include embedding model, chunk size and overlap, isolating vector spaces.
        retrieval = run_retrieval(
            dataset, user_id=user_id, top_k=max(10, settings.retrieval_top_k),
            output_dir=output_dir / str(item["name"]) / "retrieval", settings=settings,
        )
        answer = run_answer(
            dataset, user_id=user_id, output_dir=output_dir / str(item["name"]) / "answer",
            seed=int(config.get("seed", 42)), settings=settings,
        )
        latencies = [case["latency_ms"] for case in answer["cases"]]
        reports.append({
            "name": str(item["name"]), "configuration": allowed,
            "hit_at_1": retrieval["summary"]["hit_rate_at_1"],
            "hit_at_5": retrieval["summary"]["hit_rate_at_5"],
            "mrr": retrieval["summary"]["mrr"],
            "answer_correctness": answer["summary"]["judge_correct_rate"],
            "refusal_accuracy": answer["summary"]["unanswerable_refusal_accuracy"],
            "p50_latency_ms": statistics.median(latencies) if latencies else None,
            "retrieval_json": retrieval["run_id"] + ".json",
            "answer_summary": answer["summary"],
        })
    output_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    raw_path = output_dir / "experiments.json"
    raw_path.write_text(json.dumps({"generated_at_utc": now, "seed": config.get("seed", 42), "runs": reports}, indent=2), encoding="utf-8")
    columns = ["Configuration", "hit@1", "hit@5", "MRR", "Answer correctness", "Refusal accuracy", "p50 latency (ms)"]
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] + ["---:"] * (len(columns) - 1)) + " |"]
    for row in reports:
        cells = [row["name"]] + ["not measured" if row[key] is None else f"{row[key]:.4f}" for key in ("hit_at_1", "hit_at_5", "mrr", "answer_correctness", "refusal_accuracy")] + ["not measured" if row["p50_latency_ms"] is None else f"{row['p50_latency_ms']:.1f}"]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", f"Generated from a real run at {now}. Raw output: `{raw_path.name}`.", ""]
    (output_dir / "results.md").write_text("\n".join(lines), encoding="utf-8")
    return reports


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("eval/experiments.yaml"))
    parser.add_argument("--output-dir", type=Path, default=Path("eval/results"))
    args = parser.parse_args()
    try:
        run(args.config, output_dir=args.output_dir)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
