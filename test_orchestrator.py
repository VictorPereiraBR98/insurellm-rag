"""
Self-check for orchestrator/answer.py. Pure-logic tests cost nothing. The
control-flow tests swap in a canned completion() and a fake retriever/wiki
fetch_context, so this whole file makes zero real API calls and touches no
real vector DB.
"""

import json

from langchain_core.documents import Document

import orchestrator.answer as orch
from wiki_implementation import answer_iterative as wiki_iterative_backend


# ---------------------------------------------------------------------------
# Pure logic - no mocking needed
# ---------------------------------------------------------------------------


def test_round_robin_merge_gives_every_query_a_fair_share():
    """The regression test for the bug the design review caught: naive
    concatenate-then-truncate would let query 1's own 10 distinct results fill
    the cap before query 2's results are ever considered."""
    query1_docs = [Document(page_content=f"a{i}") for i in range(10)]
    query2_docs = [Document(page_content="b0")]

    merged = orch.round_robin_merge([query1_docs, query2_docs], cap=10)

    contents = [d.page_content for d in merged]
    assert "b0" in contents, "query 2's unique result must survive the merge, not just query 1's"
    assert len(merged) == 10


def test_round_robin_merge_dedupes_by_content():
    query1_docs = [Document(page_content="x"), Document(page_content="y")]
    query2_docs = [Document(page_content="x"), Document(page_content="z")]

    merged = orch.round_robin_merge([query1_docs, query2_docs], cap=10)

    contents = [d.page_content for d in merged]
    assert contents.count("x") == 1, "duplicate content across query variants must be deduped"
    assert set(contents) == {"x", "y", "z"}


def test_round_robin_merge_handles_empty_lists():
    merged = orch.round_robin_merge([[], []], cap=10)
    assert merged == []


def test_augmented_question_keeps_original_question_text():
    result = orch.augmented_question("What is Insurellm's founding year?", "the exact founder name")
    assert "What is Insurellm's founding year?" in result
    assert "the exact founder name" in result


# ---------------------------------------------------------------------------
# Control flow - fake completion(), fake retriever, fake wiki fetch_context
# ---------------------------------------------------------------------------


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


def fake_completion(payloads, calls_log):
    """Returns a completion() stand-in that yields each payload in order (dicts are
    JSON-encoded for structured calls, plain strings are used as-is for the final
    plain-text compose call), and records every call's kwargs for inspection."""
    queue = list(payloads)

    def _fake(**kwargs):
        calls_log.append(kwargs)
        assert queue, "completion() called more times than the test expected"
        item = queue.pop(0)
        content = json.dumps(item) if isinstance(item, dict) else item
        return FakeResponse(content)

    return _fake


class FakeRetriever:
    def __init__(self, docs):
        self._docs = docs

    def invoke(self, question, k):
        return list(self._docs)[:k]


def with_fakes(payloads, retriever_docs, run):
    """Swaps orchestrator.answer.completion and .retriever for fakes, restores after."""
    original_completion = orch.completion
    original_retriever = orch.retriever
    calls_log = []
    orch.completion = fake_completion(payloads, calls_log)
    orch.retriever = FakeRetriever(retriever_docs or [Document(page_content="chunk")])
    try:
        result = run()
        return result, calls_log
    finally:
        orch.completion = original_completion
        orch.retriever = original_retriever


def test_sufficient_path_skips_wiki():
    def fake_wiki_fetch(question):
        raise AssertionError("wiki fallback must not be called when RAG is sufficient")

    original_wiki_fetch = wiki_iterative_backend.fetch_context
    wiki_iterative_backend.fetch_context = fake_wiki_fetch
    try:
        (answer, docs), calls_log = with_fakes(
            payloads=[
                {"variants": ["variant one", "variant two", "variant three"]},
                {"missing": "", "sufficient": True, "answer": "The answer is 2015."},
            ],
            retriever_docs=[Document(page_content="Insurellm was founded in 2015.")],
            run=lambda: orch.answer_question("When was Insurellm founded?"),
        )
    finally:
        wiki_iterative_backend.fetch_context = original_wiki_fetch

    assert orch.last_path == "rag_only"
    assert answer == "The answer is 2015."
    assert len(calls_log) == 2, "expand + rag_attempt only, no wiki, no compose"


def test_insufficient_path_hint_reaches_wiki_but_not_final_answer():
    captured_wiki_question = {}

    def fake_wiki_fetch(question):
        captured_wiki_question["value"] = question
        return [Document(page_content="wiki fact", metadata={"source": "wiki-vault/x.md"})]

    original_wiki_fetch = wiki_iterative_backend.fetch_context
    wiki_iterative_backend.fetch_context = fake_wiki_fetch
    try:
        (answer, docs), calls_log = with_fakes(
            payloads=[
                {"variants": ["variant one", "variant two", "variant three"]},
                {"missing": "the exact customer name", "sufficient": False, "answer": "draft, discarded"},
                "The final composed answer.",
            ],
            retriever_docs=[Document(page_content="some rag chunk")],
            run=lambda: orch.answer_question("Which customer pays the most?"),
        )
    finally:
        wiki_iterative_backend.fetch_context = original_wiki_fetch

    assert orch.last_path == "rag_then_wiki"
    assert answer == "The final composed answer."
    assert "the exact customer name" in captured_wiki_question["value"], "hint must reach the wiki fallback"
    assert "Which customer pays the most?" in captured_wiki_question["value"]

    final_call = calls_log[-1]
    final_prompt_text = json.dumps(final_call["messages"])
    assert "the exact customer name" not in final_prompt_text, "hint must not leak into the final answer prompt"
    assert "Which customer pays the most?" in final_prompt_text, "final compose must still ask the real question"

    doc_sources = [d.metadata.get("source") for d in docs]
    assert "wiki-vault/x.md" in doc_sources, "wiki doc must be merged into the returned context"


def test_stage_seconds_keys_match_path_taken():
    def fake_wiki_fetch(question):
        return [Document(page_content="wiki fact", metadata={"source": "wiki-vault/x.md"})]

    original_wiki_fetch = wiki_iterative_backend.fetch_context
    wiki_iterative_backend.fetch_context = fake_wiki_fetch
    try:
        with_fakes(
            payloads=[
                {"variants": ["v1", "v2", "v3"]},
                {"missing": "", "sufficient": True, "answer": "ok"},
            ],
            retriever_docs=[Document(page_content="chunk")],
            run=lambda: orch.answer_question("easy question"),
        )
        assert "wiki" not in orch.last_stage_seconds, "rag_only path should not have a wiki timing entry"
        assert set(orch.last_stage_seconds) >= {"expand", "retrieve", "rag_attempt", "total"}

        with_fakes(
            payloads=[
                {"variants": ["v1", "v2", "v3"]},
                {"missing": "x", "sufficient": False, "answer": "draft"},
                "final answer",
            ],
            retriever_docs=[Document(page_content="chunk")],
            run=lambda: orch.answer_question("hard question"),
        )
        assert "wiki" in orch.last_stage_seconds, "rag_then_wiki path should have a wiki timing entry"
    finally:
        wiki_iterative_backend.fetch_context = original_wiki_fetch


if __name__ == "__main__":
    test_round_robin_merge_gives_every_query_a_fair_share()
    test_round_robin_merge_dedupes_by_content()
    test_round_robin_merge_handles_empty_lists()
    test_augmented_question_keeps_original_question_text()
    test_sufficient_path_skips_wiki()
    test_insufficient_path_hint_reaches_wiki_but_not_final_answer()
    test_stage_seconds_keys_match_path_taken()
    print("OK")
