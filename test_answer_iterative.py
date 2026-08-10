"""
Self-check for answer_iterative.py's plan/fetch/critique loop control flow. No API
calls - swaps in a canned completion() function, so this costs nothing. Uses real
page titles from wiki-vault/ (no vault mocking needed) so resolve_title() behaves
exactly as it would for a real question.
"""

import json

import wiki_implementation.answer_iterative as ai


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


def fake_completion(payloads):
    """A completion() stand-in that yields each payload (a dict) as JSON, in order,
    and fails loudly if called more times than payloads provided."""
    queue = list(payloads)

    def _fake(**kwargs):
        assert queue, "completion() called more times than the test expected"
        return FakeResponse(json.dumps(queue.pop(0)))

    return _fake


def with_fake_completion(payloads, run):
    original = ai.completion
    ai.completion = fake_completion(payloads)
    try:
        return run()
    finally:
        ai.completion = original


def test_stops_early_when_critique_says_enough():
    docs = with_fake_completion(
        [
            {"strategy": "test", "page_titles": ["Carlos Rodriguez", "NotARealPage123"]},
            {"have_enough": True, "missing": "", "next_titles": []},
        ],
        lambda: ai.fetch_context("irrelevant question"),
    )

    assert len(ai.last_calls) == 2, "should stop after the first critique says enough"
    assert len(ai.last_rounds) == 1
    assert ai.last_rounds[0]["resolved"] == ["Carlos Rodriguez"]
    assert ai.last_rounds[0]["failed"] == ["NotARealPage123"]
    assert [d.metadata["source"] for d in docs] == ["employees/Carlos Rodriguez.md"]


def test_respects_max_rounds_cap():
    docs = with_fake_completion(
        [
            {"strategy": "test", "page_titles": ["Carlos Rodriguez"]},
            {"have_enough": False, "missing": "more", "next_titles": ["Avery Lancaster"]},
            {"have_enough": False, "missing": "more", "next_titles": ["Insurellm"]},
        ],
        lambda: ai.fetch_context("irrelevant question"),
    )

    assert len(ai.last_rounds) == ai.MAX_ROUNDS
    assert "critique" not in ai.last_rounds[-1], "last round should skip the critique call"
    assert len(ai.last_calls) == 1 + (ai.MAX_ROUNDS - 1), "plan + one critique per non-final round"
    assert len(docs) == 3


def test_never_repeats_a_tried_title():
    with_fake_completion(
        [
            {"strategy": "test", "page_titles": ["Carlos Rodriguez"]},
            {
                "have_enough": False,
                "missing": "more",
                "next_titles": ["Carlos Rodriguez", "Avery Lancaster"],
            },
            {"have_enough": True, "missing": "", "next_titles": []},
        ],
        lambda: ai.fetch_context("irrelevant question"),
    )

    assert ai.last_rounds[1]["requested"] == ["Avery Lancaster"], "must not re-fetch a tried title"


if __name__ == "__main__":
    test_stops_early_when_critique_says_enough()
    test_respects_max_rounds_cap()
    test_never_repeats_a_tried_title()
    print("OK")
