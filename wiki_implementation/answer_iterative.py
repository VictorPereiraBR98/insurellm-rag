"""
Iterative wiki retrieval: plan -> fetch -> critique -> repeat, instead of answer.py's
single index-only guess. Matches fetch_context/answer_question so it's a drop-in
alternative backend for evaluation/eval.py and the Gradio apps - see evaluator.py's
BACKENDS dict, where this is compared side by side against the single-shot agent.

Motivation (from evaluation/logs/): the single-shot agent sometimes repeats the same
title to fill its page quota, invents titles that don't exist, or simply can't tell
from index.md's one-line summaries which page holds the fact it needs. Splitting
selection into rounds lets it see what it actually got, notice a pick failed to
resolve, and try something else instead of being stuck with one shot.

Costs more per question than answer.py's 2 calls (up to 1 + 2*(MAX_ROUNDS-1) + 1).
Easy questions should still converge after round 1 (the critique says "have_enough"
immediately) at close to the same cost; the extra spend should concentrate on
questions the single-shot agent was getting wrong anyway.
"""

from dotenv import load_dotenv
from litellm import completion
from pydantic import BaseModel, Field
from langchain_core.documents import Document

from wiki_implementation.answer import (
    MODEL,
    NUM_RETRIES,
    REASONING_EFFORT,
    SYSTEM_PROMPT,
    WIKI,
    load_page,
    resolve_title,
)

load_dotenv(override=True)

MAX_ROUNDS = 3
PAGES_PER_ROUND = 5

last_calls = []

# One dict per round this question ran: {requested, resolved, failed, critique}.
# Cheapest available trace of the loop's actual behaviour, for logging/instrumentation -
# no extra LLM call, just keeping data the calls already returned. Cleared per question.
last_rounds = []


class RetrievalPlan(BaseModel):
    strategy: str = Field(
        description="1-2 sentences: what specific facts are needed to answer the "
        "question, and which pages most likely hold them."
    )
    page_titles: list[str] = Field(
        description=f"Up to {PAGES_PER_ROUND} page titles to open first, matching the index exactly."
    )


class RetrievalCritique(BaseModel):
    have_enough: bool = Field(
        description="True only if the pages read so far are enough to fully answer the question."
    )
    missing: str = Field(
        description="If not have_enough: the specific fact or entity still missing. Empty otherwise."
    )
    next_titles: list[str] = Field(
        description=f"Up to {PAGES_PER_ROUND} NEW page titles to try next, matching the index "
        "exactly. Must not repeat a title already tried, and must not repeat a title already "
        "reported as not found."
    )


def fetch_context(question: str) -> list[Document]:
    """Plan which pages are needed, fetch them, critique whether that's enough, and
    repeat for up to MAX_ROUNDS rounds instead of guessing once."""
    last_calls.clear()
    last_rounds.clear()
    index = (WIKI / "index.md").read_text(encoding="utf-8")

    plan_response = completion(
        model=MODEL,
        messages=[
            {
                "role": "user",
                "content": f"{index}\n\nQuestion: {question}\n\n"
                f"Plan how to answer this: what specific facts are needed, and which "
                f"pages are most likely to hold them?",
            }
        ],
        response_format=RetrievalPlan,
        reasoning_effort=REASONING_EFFORT,
        num_retries=NUM_RETRIES,
    )
    last_calls.append(plan_response)
    plan = RetrievalPlan.model_validate_json(plan_response.choices[0].message.content)

    tried_titles: set[str] = set()
    failed_titles: set[str] = set()
    docs_by_source: dict[str, Document] = {}
    next_titles = plan.page_titles[:PAGES_PER_ROUND]

    for round_num in range(MAX_ROUNDS):
        new_titles = [t for t in next_titles if t not in tried_titles][:PAGES_PER_ROUND]
        if not new_titles:
            break
        tried_titles.update(new_titles)

        resolved_titles = []
        for title in new_titles:
            record = resolve_title(title)
            if record:
                doc = load_page(record)
                docs_by_source[doc.metadata["source"]] = doc
                resolved_titles.append(record.title)
            else:
                failed_titles.add(title)

        round_log = {
            "round": round_num,
            "requested": new_titles,
            "resolved": resolved_titles,
            "failed": sorted(failed_titles),
        }
        last_rounds.append(round_log)

        if round_num == MAX_ROUNDS - 1:
            break  # no point critiquing - there's no round left to act on it

        docs = list(docs_by_source.values())
        context = "\n\n".join(f"[{d.metadata['source']}]\n{d.page_content}" for d in docs)
        failed_note = (
            f"\nThese titles do NOT exist in the wiki - do not request them again: "
            f"{sorted(failed_titles)}"
            if failed_titles
            else ""
        )
        critique_response = completion(
            model=MODEL,
            messages=[
                {
                    "role": "user",
                    "content": f"Question: {question}\n\nPlan: {plan.strategy}\n\n"
                    f"Pages read so far:\n{context}\n{failed_note}\n\n"
                    f"Do these pages fully answer the question? If not, say what's missing "
                    f"and which up to {PAGES_PER_ROUND} NEW pages from the index below "
                    f"(not already tried) should be read next.\n\n{index}",
                }
            ],
            response_format=RetrievalCritique,
            reasoning_effort=REASONING_EFFORT,
            num_retries=NUM_RETRIES,
        )
        last_calls.append(critique_response)
        critique = RetrievalCritique.model_validate_json(critique_response.choices[0].message.content)
        round_log["critique"] = critique.model_dump()

        if critique.have_enough:
            break
        next_titles = critique.next_titles[:PAGES_PER_ROUND]

    return list(docs_by_source.values())


def combined_question(question: str, history: list[dict] = []) -> str:
    """
    Combine all the user's messages into a single string.
    """
    prior = "\n".join(m["content"] for m in history if m["role"] == "user")
    return prior + "\n" + question


def answer_question(question: str, history: list[dict] = []) -> tuple[str, list[Document]]:
    """
    Answer the given question using the wiki; return the answer and the context documents.
    """
    combined = combined_question(question, history)
    docs = fetch_context(combined)
    context = "\n\n".join(doc.page_content for doc in docs)
    messages = [{"role": "system", "content": SYSTEM_PROMPT.format(context=context)}]
    messages.extend(history)
    messages.append({"role": "user", "content": question})
    response = completion(
        model=MODEL, messages=messages, reasoning_effort=REASONING_EFFORT, num_retries=NUM_RETRIES
    )
    last_calls.append(response)
    return response.choices[0].message.content, docs


if __name__ == "__main__":
    answer, docs = answer_question("When was Insurellm founded?")
    print(f"Answer: {answer}")
    print(f"Pages used: {[d.metadata['source'] for d in docs]}")
    print(f"Rounds: {len(last_rounds)}, LLM calls: {len(last_calls)}")
    assert docs, "expected at least one retrieved page"
    assert "2015" in answer, "expected the founding year in the answer"
    print("OK")
