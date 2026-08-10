"""
Self-check for evaluator.py's partial-results handling. Fault-injects a backend that
raises instead of calling an LLM, so this makes no API calls and costs nothing.
"""

import json

import evaluator
from evaluation import eval as eval_module
from evaluation.eval import evaluate_all_retrieval
from evaluation.test import TestQuestion


def fake_docs(question: str):
    """Every keyword hits at rank 1, so a scored test yields MRR 1.0."""

    class Doc:
        page_content = "Insurellm was founded in 2015 by Avery Lancaster. Carllm is a product."
        metadata = {"source": "fake.md"}

    return [Doc()]


def flaky(fail_every: int):
    """fetch_context that raises on every Nth call, mimicking a 429 mid-run."""
    calls = {"n": 0}

    def fetch(question: str):
        calls["n"] += 1
        if calls["n"] % fail_every == 0:
            raise RuntimeError("simulated rate limit")
        return fake_docs(question)

    return fetch


def test_generator_survives_failures():
    """A raising test must not close the generator - later tests still arrive."""
    yielded = list(evaluate_all_retrieval(flaky(2)))
    errors = [error for *_, error in yielded if error]
    scored = [r for _, r, _, error in yielded if not error]

    assert len(yielded) > 2, "generator stopped early instead of continuing past a failure"
    assert errors, "expected simulated failures to be reported"
    assert scored, "expected the non-failing tests to still score"
    assert "RuntimeError" in errors[0]
    assert len(errors) + len(scored) == len(yielded)


def test_partial_results_reported():
    evaluator.BACKENDS["_test"] = (flaky(2), None)
    try:
        html, df = evaluator.run_retrieval_evaluation("_test", progress=lambda *a, **k: None)
    finally:
        del evaluator.BACKENDS["_test"]

    assert "Partial results" in html, "partial-run banner missing"
    assert "RuntimeError" in html, "failure breakdown missing"
    assert "Mean Reciprocal Rank" in html, "averages should still render"
    assert list(df.columns) == ["Category", "Average MRR"]
    assert not df.empty, "surviving tests should still populate the chart"


def test_clean_run_reports_complete():
    evaluator.BACKENDS["_test"] = (flaky(10**9), None)  # never fails
    try:
        html, df = evaluator.run_retrieval_evaluation("_test", progress=lambda *a, **k: None)
    finally:
        del evaluator.BACKENDS["_test"]

    assert "Evaluation Complete" in html, "clean runs should still show the green banner"
    assert "Partial results" not in html and "No tests scored" not in html
    assert not df.empty


def test_total_failure_reported():
    evaluator.BACKENDS["_test"] = (flaky(1), None)
    try:
        html, df = evaluator.run_retrieval_evaluation("_test", progress=lambda *a, **k: None)
    finally:
        del evaluator.BACKENDS["_test"]

    assert "No tests scored" in html, "expected the all-failed banner, not a crash"
    assert "simulated rate limit" in html
    assert list(df.columns) == ["Category", "Average MRR"], "chart columns must survive"
    assert df.empty


class FakeUsage:
    prompt_tokens = 10
    completion_tokens = 5


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeResponse:
    def __init__(self, content):
        self.choices = [FakeChoice(content)]
        self.usage = FakeUsage()


def test_evaluate_answer_reports_nonnegative_latency():
    """evaluate_answer's 4th return value must be the answer_question_fn's own
    wall-clock time (judge time excluded) - a plain non-negative float."""
    test = TestQuestion(
        question="q", keywords=["k"], reference_answer="ref", category="direct_fact"
    )
    judge_payload = json.dumps(
        {"feedback": "fine", "accuracy": 5, "completeness": 5, "relevance": 5}
    )
    original_completion = eval_module.completion
    eval_module.completion = lambda **kwargs: FakeResponse(judge_payload)
    try:
        result = eval_module.evaluate_answer(test, answer_question_fn=lambda q: ("an answer", []))
    finally:
        eval_module.completion = original_completion

    assert len(result) == 4, "evaluate_answer must return a 4-tuple including latency"
    _, _, _, latency_seconds = result
    assert isinstance(latency_seconds, float)
    assert latency_seconds >= 0.0


if __name__ == "__main__":
    test_generator_survives_failures()
    test_partial_results_reported()
    test_clean_run_reports_complete()
    test_total_failure_reported()
    test_evaluate_answer_reports_nonnegative_latency()
    print("OK")
