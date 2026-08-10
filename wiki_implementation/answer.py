"""
Q&A agent over the wiki-vault, matching implementation/answer.py's
fetch_context/answer_question interface so it's a drop-in alternative
backend for evaluation/eval.py and the Gradio apps.

The wiki has no vector index, so its "retrieval" is a single small-model
call that reads index.md (titles + one-line summaries) and picks which
pages to open - the same "read index.md first, open only what you need"
workflow documented in wiki-vault/CLAUDE.md, simplified to one shot instead
of multi-hop link following.
"""

import re

from dotenv import load_dotenv
from litellm import completion
from pydantic import BaseModel, Field
from langchain_core.documents import Document

from wiki_implementation.build_wiki import WIKI, load_existing_records

load_dotenv(override=True)

# Swapped from gpt-4.1-nano to test whether a stronger reasoning model handles the
# wiki's cross-entity questions better - nano doesn't support reasoning_effort, so
# reverting the model back requires dropping that kwarg from the completion() calls too.
MODEL = "gpt-5-mini"
REASONING_EFFORT = "medium"
MAX_PAGES = 10
LINK_RE = re.compile(r"\[\[(.+?)\]\]")

# Feeding up to MAX_PAGES whole wiki pages per question burns tokens fast enough to hit
# OpenAI's per-minute limit during a full eval run. litellm retries with backoff and
# honours the retry-after header; the eval is sequential anyway, so waiting is free.
NUM_RETRIES = 6

SYSTEM_PROMPT = """
You are a knowledgeable, friendly assistant representing the company Insurellm.
You are chatting with a user about Insurellm.
If relevant, use the given context to answer any question.
If you don't know the answer, say so.
Context:
{context}
"""

_records = {r.title: r for r in load_existing_records()}

# ponytail: raw litellm responses from the most recent question, so a UI can report
# tokens/cost without re-plumbing return types. Cleared at the top of fetch_context.
last_calls = []

# The model's raw page picks (titles as it wrote them, before title-cleanup/lookup) -
# the cheapest available trace of "why these pages": no extra LLM call, just keeping
# data the call already returned. Cleared at the top of fetch_context.
last_selection = []


class PageSelection(BaseModel):
    titles: list[str] = Field(
        description="Titles of the wiki pages most relevant to the question, "
        "most relevant first, matching the index exactly."
    )


def resolve_title(title: str):
    """Resolve a model-returned page title to its PageRecord, or None if no real page
    matches. Shared by every retrieval strategy in this package so the resolution
    heuristics (and their bugs/fixes) live in exactly one place."""
    title = title.strip()
    if title not in _records:
        # Models echo the index listing's own syntax instead of the bare title:
        # either "[[Title]]" or the whole line, "[[Title]] - summary text...".
        # Take the first wikilink if there is one, else the text before the dash.
        # Only done when the bare title didn't already match exactly - some real
        # titles ("Insurellm — Overview") contain a dash themselves, and blindly
        # splitting on it would truncate them to the wrong (still-valid) title.
        link = LINK_RE.search(title)
        title = (link.group(1) if link else title.split("—")[0]).strip()
    return _records.get(title)


def load_page(record) -> Document:
    text = (WIKI / record.rel_path).read_text(encoding="utf-8")
    return Document(page_content=text, metadata={"source": record.rel_path})


def fetch_context(question: str) -> list[Document]:
    """
    Ask a small model which wiki pages are relevant, then load their full content.
    """
    last_calls.clear()
    last_selection.clear()
    index = (WIKI / "index.md").read_text(encoding="utf-8")
    prompt = f"{index}\n\nQuestion: {question}\n\nWhich up to {MAX_PAGES} pages are most relevant?"
    response = completion(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        response_format=PageSelection,
        reasoning_effort=REASONING_EFFORT,
        num_retries=NUM_RETRIES,
    )
    last_calls.append(response)
    selection = PageSelection.model_validate_json(response.choices[0].message.content)
    last_selection.extend(selection.titles)

    docs = []
    for title in selection.titles[:MAX_PAGES]:
        record = resolve_title(title)
        if not record:
            continue
        docs.append(load_page(record))
    return docs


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
    assert docs, "expected at least one retrieved page"
    assert "2015" in answer, "expected the founding year in the answer"
    print("OK")
