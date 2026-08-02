# Insurellm RAG

Chatbot over the Insurellm knowledge base. Two retrieval backends, one shared
evaluation harness so you can tell whether a change actually helped.

Lifted from the `week5` lab of [llm_engineering](https://github.com/ed-donner/llm_engineering).

## Setup

```bash
uv sync
cp .env.example .env        # add your OPENAI_API_KEY
python implementation/ingest.py   # builds vector_db/ (~1 min, costs a few cents)
python app.py                     # Gradio chat on http://localhost:7860
```

## Layout

| Path | What |
|---|---|
| `knowledge-base/` | 76 raw source docs. The ground truth — everything else derives from this. |
| `wiki-vault/` | Generated cross-linked wiki (Obsidian-style `[[wikilinks]]`). See its `CLAUDE.md` for the schema. |
| `implementation/` | **Vector RAG.** `ingest.py` chunks + embeds into Chroma; `answer.py` retrieves and answers. |
| `wiki_implementation/` | **Wiki agent.** No vectors — the LLM reads `wiki-vault/index.md` and picks which pages to open. `build_wiki.py` regenerates the vault from `knowledge-base/`. |
| `pro_implementation/` | Advanced RAG: query rewriting, re-ranking, LLM-driven chunking into its own `preprocessed_db/`. |
| `evaluation/` | LLM-as-judge. Retrieval scored by MRR/nDCG, answers by accuracy/completeness/relevance. Questions in `tests.jsonl`. |
| `app.py` | Gradio chat UI (vector RAG backend). |
| `evaluator.py` | Gradio dashboard A/B-ing vector RAG vs the wiki agent. |

Run scripts from the repo root — modules import as packages (`implementation.answer`).

## Regenerating the wiki

```bash
python wiki_implementation/build_wiki.py   # knowledge-base/ -> wiki-vault/ (many LLM calls)
```

## Models

`gpt-4.1-nano` for chat/judging, `text-embedding-3-large` for embeddings, via
`litellm` or the `langchain-openai` wrappers. Swap the model strings at the top
of each `answer.py`.
