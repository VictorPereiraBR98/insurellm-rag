"""Evaluate the progressive-disclosure agent on the short or full JSONL set."""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, Field

from agentic_wiki_qa.answer import WIKI_ROOT, answer_question
from evaluation.logger import LOG_DIR
from evaluation.test import TestQuestion, load_tests

load_dotenv(override=True)

JUDGE_MODEL = os.getenv("AGENTIC_WIKI_JUDGE_MODEL", os.getenv("AGENTIC_WIKI_MODEL", "gpt-6-luna"))
JUDGE_REASONING_EFFORT = os.getenv("AGENTIC_WIKI_REASONING_EFFORT", "low")
OPENAI_CLIENT = OpenAI()


class AnswerScore(BaseModel):
    accuracy: float = Field(description="Factual correctness from 1 (wrong) to 5 (ideal).")
    completeness: float = Field(description="Coverage of all requested/reference facts from 1 to 5.")
    relevance: float = Field(description="Direct relevance without unnecessary material from 1 to 5.")
    feedback: str = Field(description="Concise explanation of the scores.")


def _score(test: TestQuestion, answer: str) -> tuple[AnswerScore, dict[str, int]]:
    response = OPENAI_CLIENT.responses.parse(
        model=JUDGE_MODEL,
        input=[
            {
                "role": "system",
                "content": (
                    "Judge the answer against the question and reference answer. Score accuracy, "
                    "completeness, and relevance from 1 to 5. Judge semantic correctness rather "
                    "than exact wording. Give accuracy 1 only when the answer is materially false "
                    "or contradicts the question/reference; a supported, plausible interpretation "
                    "must not be treated as false merely because the reference omitted it. Do not "
                    "penalize accurate, relevant extra details. Penalize additions only when they "
                    "are materially unsupported, contradictory, or distract from the requested "
                    "answer. Give completeness 5 when the answer covers the facts needed to answer "
                    "the question; do not require incidental reference details that the question "
                    "does not ask for."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Question:\n{test.question}\n\nGenerated answer:\n{answer}\n\n"
                    f"Reference answer:\n{test.reference_answer}"
                ),
            },
        ],
        text_format=AnswerScore,
        reasoning={"effort": JUDGE_REASONING_EFFORT},
    )
    usage = response.usage
    judge_usage = {
        "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
        "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
    }
    return response.output_parsed, judge_usage


def evaluate(dataset: str = "short", limit: int | None = None) -> Path:
    tests = load_tests(dataset)
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        tests = tests[:limit]
    if not tests:
        raise ValueError("The selected evaluation dataset contains no questions")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    dataset_label = dataset if dataset in {"short", "full"} else Path(dataset).stem
    log_path = LOG_DIR / f"{stamp}_progressive_wiki_{dataset_label}.jsonl"
    aggregate = defaultdict(list)
    recovery_count = 0
    total_latency = 0.0

    for index, test in enumerate(tests, start=1):
        started = time.perf_counter()
        result = answer_question(test.question)
        latency = time.perf_counter() - started
        score, judge_usage = _score(test, result.answer)
        total_latency += latency
        recovery_count += bool(result.metadata["recovery_used"])
        for metric in ("accuracy", "completeness", "relevance"):
            aggregate[metric].append(getattr(score, metric))
            aggregate[f"{test.category}:{metric}"].append(getattr(score, metric))

        read_paths = result.metadata["pages_read"]
        page_text = "\n".join(
            (WIKI_ROOT / Path(path).relative_to("wiki-vault")).read_text(encoding="utf-8")
            for path in read_paths
        )
        matched_keywords = [kw for kw in test.keywords if kw.casefold() in page_text.casefold()]
        record = {
            "question": test.question,
            "category": test.category,
            "answer": result.answer,
            "reference_answer": test.reference_answer,
            "scores": score.model_dump(),
            "latency_seconds": round(latency, 3),
            "pages_read": read_paths,
            "page_count": len(read_paths),
            "keyword_coverage": len(matched_keywords) / len(test.keywords) if test.keywords else 1.0,
            "matched_keywords": matched_keywords,
            "judge_usage": judge_usage,
            "workflow": result.metadata,
        }
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(
            f"[{index}/{len(tests)}] {test.category}: accuracy={score.accuracy:.1f} "
            f"completeness={score.completeness:.1f} relevance={score.relevance:.1f} "
            f"latency={latency:.2f}s pages={len(read_paths)} recovery={result.metadata['recovery_used']}"
        )

    print("\nSummary")
    for metric in ("accuracy", "completeness", "relevance"):
        values = aggregate[metric]
        print(f"{metric}: {sum(values) / len(values):.2f}/5")
    print(f"Average latency: {total_latency / len(tests):.2f}s")
    print(f"Checker discovery recovery rate: {recovery_count / len(tests):.1%}")
    print(f"Detailed log: {log_path}")
    return log_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        default="short",
        help="short (default), full, or a path to a JSONL question set",
    )
    parser.add_argument(
        "--limit", type=int, help="Evaluate only the first N questions from the selected set"
    )
    args = parser.parse_args()
    evaluate(args.dataset, args.limit)


if __name__ == "__main__":
    main()
