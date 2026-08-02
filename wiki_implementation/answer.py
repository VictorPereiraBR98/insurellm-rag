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

from dotenv import load_dotenv
from litellm import completion
from pydantic import BaseModel, Field
from langchain_core.documents import Document

from wiki_implementation.build_wiki import WIKI, load_existing_records

load_dotenv(override=True)

MODEL = "gpt-4.1-nano"
MAX_PAGES = 10

SYSTEM_PROMPT = """
You are a knowledgeable, friendly assistant representing the company Insurellm.
You are chatting with a user about Insurellm.
If relevant, use the given context to answer any question.
If you don't know the answer, say so.
Context:
{context}
"""

_records = {r.title: r for r in load_existing_records()}


class PageSelection(BaseModel):
    titles: list[str] = Field(
        description="Titles of the wiki pages most relevant to the question, "
        "most relevant first, matching the index exactly."
    )


def fetch_context(question: str) -> list[Document]:
    """
    Ask a small model which wiki pages are relevant, then load their full content.
    """
    index = (WIKI / "index.md").read_text(encoding="utf-8")
    prompt = f"{index}\n\nQuestion: {question}\n\nWhich up to {MAX_PAGES} pages are most relevant?"
    response = completion(
        model=MODEL, messages=[{"role": "user", "content": prompt}], response_format=PageSelection
    )
    selection = PageSelection.model_validate_json(response.choices[0].message.content)

    docs = []
    for title in selection.titles[:MAX_PAGES]:
        # Models often echo the "[[Title]]" bracket syntax from the index listing
        # itself instead of the bare title - strip it before the exact-match lookup.
        title = title.strip().removeprefix("[[").removesuffix("]]").strip()
        record = _records.get(title)
        if not record:
            continue
        text = (WIKI / record.rel_path).read_text(encoding="utf-8")
        docs.append(Document(page_content=text, metadata={"source": record.rel_path}))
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
    response = completion(model=MODEL, messages=messages)
    return response.choices[0].message.content, docs


if __name__ == "__main__":
    answer, docs = answer_question("When was Insurellm founded?")
    print(f"Answer: {answer}")
    print(f"Pages used: {[d.metadata['source'] for d in docs]}")
    assert docs, "expected at least one retrieved page"
    assert "2015" in answer, "expected the founding year in the answer"
    print("OK")
