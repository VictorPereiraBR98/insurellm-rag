"""
Cost/latency-optimized backend: try cheap RAG first, only pay for the expensive
wiki agent when RAG genuinely can't answer. Matches implementation/answer.py's and
wiki_implementation/answer.py's fetch_context/answer_question interface so it's a
drop-in backend for evaluation/eval.py and evaluator.py's BACKENDS dict.

Rationale (measured this session): the wiki agent (gpt-5-mini + medium reasoning)
scores much better than plain RAG on multi-hop/aggregate questions, but costs
~5x more per question and is noticeably slower. Most questions don't need it -
direct-fact/numerical/temporal/comparative questions already score well on cheap
RAG. So: expand the query, retrieve with a cheap model, let the same cheap model
attempt an answer and self-report whether it actually had enough to work with;
only escalate to the wiki agent - seeded with a hint about what's missing - when
it doesn't. See evaluator.py's "Orchestrator" backend entry, and
evaluation/compare_report.py for how the resulting path_taken/cost/latency
breakdown gets reported.
"""

import time

from dotenv import load_dotenv
from litellm import completion
from pydantic import BaseModel, Field
from langchain_core.documents import Document

from implementation.answer import RETRIEVAL_K, combined_question, retriever
from wiki_implementation import answer as wiki_backend
from wiki_implementation import answer_iterative as wiki_iterative_backend

load_dotenv(override=True)

MODEL_EXPAND = "gpt-5-mini"
EXPAND_REASONING_EFFORT = "minimal"  # gpt-5-mini has no "none" tier; this is the cheapest
MODEL_COMPOSE = wiki_backend.MODEL  # reused - "gpt-5-mini"
COMPOSE_REASONING_EFFORT = wiki_backend.REASONING_EFFORT  # reused - "medium"
NUM_VARIANTS = 3
NUM_RETRIES = 6

# Same instrumentation pattern as wiki_backend.last_calls / answer_iterative.last_rounds:
# module-level, cleared at the top of answer_question, read by evaluator.py's
# extra_fn after the fact so cost/timing/path can be logged without re-plumbing
# return types through every call site.
last_path = ""  # "rag_only" | "rag_then_wiki"
last_calls = []  # every litellm response made this question, across all stages
last_stage_seconds = {}  # {"expand", "retrieve", "rag_attempt", "wiki"?, "total"}


class QueryVariants(BaseModel):
    variants: list[str] = Field(
        description=f"{NUM_VARIANTS} alternate phrasings of the question, worded "
        "differently enough to surface documents the original phrasing might miss."
    )


class RagAttempt(BaseModel):
    # Field order matters: the model reasons about what's missing and whether it
    # has enough BEFORE writing the answer, instead of judging sufficiency after
    # already committing to a fluent-sounding answer (which biases toward "sufficient").
    missing: str = Field(description="The specific fact or entity still needed, if any. Empty if none.")
    sufficient: bool = Field(description="True only if the given context fully answers the question.")
    answer: str = Field(description="Best-effort answer using only the given context.")


def round_robin_merge(doc_lists: list[list[Document]], cap: int) -> list[Document]:
    """Interleave rank-1 from each list, then rank-2, etc., deduping by page_content,
    capped at `cap`. NOT concatenate-then-truncate: with 4 query variants each
    returning 10 already-distinct results, concatenating and truncating to `cap`
    would always be filled entirely by the first list, making every other query
    dead weight. Round-robin gives each query a fair shot at the top `cap`."""
    merged: list[Document] = []
    seen: set[str] = set()
    max_len = max((len(lst) for lst in doc_lists), default=0)
    for rank in range(max_len):
        for lst in doc_lists:
            if rank >= len(lst):
                continue
            doc = lst[rank]
            if doc.page_content in seen:
                continue
            seen.add(doc.page_content)
            merged.append(doc)
            if len(merged) >= cap:
                return merged
    return merged


def augmented_question(question: str, missing: str) -> str:
    """Additive, not a replacement - the original question text always survives,
    so a wrong/hallucinated `missing` hint can only nudge the wiki agent's plan,
    never erase what's actually being asked."""
    return f"{question}\n\n(A prior search found related but incomplete information; still missing: {missing})"


def expand_query(question: str) -> list[str]:
    response = completion(
        model=MODEL_EXPAND,
        messages=[
            {
                "role": "user",
                "content": f"Question: {question}\n\nGive {NUM_VARIANTS} alternate phrasings "
                "of this question to widen a semantic search for it.",
            }
        ],
        response_format=QueryVariants,
        reasoning_effort=EXPAND_REASONING_EFFORT,
        num_retries=NUM_RETRIES,
    )
    last_calls.append(response)
    variants = QueryVariants.model_validate_json(response.choices[0].message.content).variants
    return [question] + variants


def fetch_context(question: str) -> list[Document]:
    """Expand + retrieve + merge only - no gate, no wiki. Called in isolation by
    evaluator.py's Retrieval Evaluation tab, so it must stay cheap and never escalate."""
    start = time.perf_counter()
    queries = expand_query(question)
    last_stage_seconds["expand"] = time.perf_counter() - start

    retrieve_start = time.perf_counter()
    doc_lists = [retriever.invoke(q, k=RETRIEVAL_K) for q in queries]
    last_stage_seconds["retrieve"] = time.perf_counter() - retrieve_start

    return round_robin_merge(doc_lists, cap=RETRIEVAL_K)


def attempt_rag_answer(question: str, history: list[dict], docs: list[Document]) -> RagAttempt:
    start = time.perf_counter()
    context = "\n\n".join(doc.page_content for doc in docs)
    messages = [
        {
            "role": "system",
            "content": "You are a knowledgeable assistant representing the company Insurellm. "
            f"Use only the given context to answer.\n\nContext:\n{context}",
        }
    ]
    messages.extend(history)
    messages.append({"role": "user", "content": question})
    response = completion(
        model=MODEL_EXPAND,
        messages=messages,
        response_format=RagAttempt,
        reasoning_effort=EXPAND_REASONING_EFFORT,
        num_retries=NUM_RETRIES,
    )
    last_calls.append(response)
    last_stage_seconds["rag_attempt"] = time.perf_counter() - start
    return RagAttempt.model_validate_json(response.choices[0].message.content)


def merge_with_wiki_docs(rag_docs: list[Document], wiki_docs: list[Document]) -> list[Document]:
    """Concatenate + dedupe by page_content only. RAG chunk sources
    (knowledge-base/...) and wiki page sources (wiki-vault/...) are different path
    namespaces for the same entities - no attempt to cross-normalize them here."""
    merged = list(rag_docs)
    seen = {d.page_content for d in rag_docs}
    for doc in wiki_docs:
        if doc.page_content not in seen:
            seen.add(doc.page_content)
            merged.append(doc)
    return merged


def compose_final_answer(question: str, history: list[dict], docs: list[Document]) -> str:
    """Always uses the original clean `question`, never the hint-augmented one fed
    to the wiki agent's retrieval - the hint must never leak into the user-facing
    answer prompt."""
    context = "\n\n".join(doc.page_content for doc in docs)
    messages = [{"role": "system", "content": wiki_backend.SYSTEM_PROMPT.format(context=context)}]
    messages.extend(history)
    messages.append({"role": "user", "content": question})
    response = completion(
        model=MODEL_COMPOSE,
        messages=messages,
        reasoning_effort=COMPOSE_REASONING_EFFORT,
        num_retries=NUM_RETRIES,
    )
    last_calls.append(response)
    return response.choices[0].message.content


def answer_question(question: str, history: list[dict] = []) -> tuple[str, list[Document]]:
    global last_path
    last_calls.clear()
    last_stage_seconds.clear()
    total_start = time.perf_counter()

    combined = combined_question(question, history)
    rag_docs = fetch_context(combined)
    attempt = attempt_rag_answer(question, history, rag_docs)

    if attempt.sufficient:
        last_path = "rag_only"
        last_stage_seconds["total"] = time.perf_counter() - total_start
        return attempt.answer, rag_docs

    last_path = "rag_then_wiki"
    wiki_start = time.perf_counter()
    wiki_docs = wiki_iterative_backend.fetch_context(augmented_question(combined, attempt.missing))
    last_calls.extend(wiki_iterative_backend.last_calls)
    last_stage_seconds["wiki"] = time.perf_counter() - wiki_start

    merged_docs = merge_with_wiki_docs(rag_docs, wiki_docs)
    answer = compose_final_answer(question, history, merged_docs)
    last_stage_seconds["total"] = time.perf_counter() - total_start
    return answer, merged_docs


if __name__ == "__main__":
    answer, docs = answer_question("When was Insurellm founded?")
    print(f"Answer: {answer}")
    print(f"Path: {last_path}")
    print(f"Pages used: {[d.metadata['source'] for d in docs]}")
    print(f"Stage seconds: {last_stage_seconds}")
    assert docs, "expected at least one retrieved doc"
    assert "2015" in answer, "expected the founding year in the answer"
    assert last_path == "rag_only", "an easy factual question should resolve without the wiki fallback"
    print("OK")
