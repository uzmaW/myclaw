"""Run the deterministic retrieval question set without a model or database."""

from __future__ import annotations

import json
from pathlib import Path

from claw.core.retrieval import rank_passages
from claw.llm.testing import deterministic_embedding

EVAL_PATH = Path(__file__).resolve().parents[1] / "evals" / "retrieval.json"


def run_eval() -> bool:
    evaluation = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
    passages = [
        {**passage, "embedding": deterministic_embedding(passage["content"])}
        for passage in evaluation["passages"]
    ]
    found = 0
    expected_answers = 0
    correct_abstentions = 0
    expected_abstentions = 0
    for question in evaluation["questions"]:
        result = rank_passages(
            deterministic_embedding(question["question"]),
            passages,
            top_k=evaluation["top_k"],
            min_score=evaluation["min_score"],
        )
        if question.get("abstain"):
            expected_abstentions += 1
            correct_abstentions += int(result["abstained"])
            continue
        expected_answers += 1
        hit = any(
            passage["document"] == question["expected_document"]
            and passage["chunk_index"] == question["expected_chunk"]
            for passage in result["passages"]
        )
        found += int(hit)

    answer_rate = found / expected_answers if expected_answers else 1.0
    abstain_rate = (
        correct_abstentions / expected_abstentions if expected_abstentions else 1.0
    )
    print(
        f"found-in-top-{evaluation['top_k']}: {found}/{expected_answers} "
        f"({answer_rate:.0%}); abstentions: "
        f"{correct_abstentions}/{expected_abstentions} ({abstain_rate:.0%})"
    )
    return found == expected_answers and correct_abstentions == expected_abstentions


def test_retrieval_eval():
    assert run_eval()


if __name__ == "__main__":
    raise SystemExit(0 if run_eval() else 1)
