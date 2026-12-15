# Insurellm Wiki QA

The current experimental path answers questions by progressively reading the
`wiki-vault/` with an OpenAI Agents SDK agent. It starts with one synthesis
page for focused questions, allows a targeted second round (up to four
synthesis pages total), and may open up to three additional entity pages. Every
draft passes through a completeness checker. If an answer says a requested fact
is unavailable, the checker first runs bounded keyword search over `wiki-vault/`.
If that finds no useful match, it can inspect up to five likely pages from the
wiki catalog and ask the answer agent for one evidence-backed repair pass.
Keyword discovery uses ripgrep when installed and a small Python text-search
fallback otherwise; either way, matching lines only locate pages for the agent
to read in full.

The earlier RAG and wiki implementations remain as legacy experiments. The
progressive-disclosure agent does not depend on them.

## Run the progressive-disclosure agent

```bash
uv sync
uv run python -m agentic_wiki_qa "Who is Insurellm's CTO?"
```

Create `.env` from `.env.example` and add your `OPENAI_API_KEY` before the
first question. `.python-version` selects the uv-managed Python 3.14 runtime.

For an interactive local browser playground, run:

```bash
uv run python -m agentic_wiki_qa.web
```

It opens a localhost chat UI and shows pages read, checker discovery searches,
recovery decisions, completeness checks, and token/request usage for each question.

Set `AGENTIC_WIKI_MODEL` in `.env` to change the model; it defaults to
`gpt-4.1-nano`. Reasoning effort defaults to `low` and can be set with
`AGENTIC_WIKI_REASONING_EFFORT`. Inspect end-to-end runs in the OpenAI Platform under
**Logs → Agents**. Chat Playground can be used to experiment with copied
prompt instructions from `agentic_wiki_qa/prompts.py`; actual runs with local
wiki file tools start through the SDK app.

## Evaluate the agent

Regular evaluations use `evaluation/short_tests.jsonl` by default. Run the
larger set explicitly when needed:

```bash
uv run python -m evaluation.agentic_eval
uv run python -m evaluation.agentic_eval --dataset full
uv run python -m evaluation.agentic_eval --dataset path/to/questions.jsonl
```

Evaluation logs are written to `evaluation/logs/` and include answer scores,
latency, page usage, keyword coverage in opened pages, checker discovery searches
and recovery decisions, and SDK token/request usage when reported.

Full Agents SDK traces are also archived as one JSON file per question under
`evaluation/traces/`, named by trace ID. These files include model inputs and
outputs plus tool arguments and results; inspect them before sharing because
they contain the full run context. The playground shows the trace ID and JSON
file path after each question. The directory is ignored by Git.

## Legacy RAG benchmark

The following benchmark describes the older RAG experiments and is retained
as historical context only. It is not part of the progressive-disclosure
workflow.

Does fancier RAG actually help? Three retrieval architectures over the same
knowledge base, scored by the same LLM-as-judge on the same 150 questions —
so the answer is measured, not asserted.

| | Vector RAG | Pro RAG (agentic) | Orchestrator (RAG + wiki fallback) |
|---|---|---|---|
| Accuracy | 4.29/5 | 4.58/5 | **4.64/5** |
| Completeness | 4.05/5 | 4.30/5 | **4.33/5** |
| Relevance | 4.65/5 | 4.79/5 | **4.89/5** |
| Avg. latency | **1.40s** | 4.25s | 8.60s |

Each added layer bought real accuracy at a real and increasing cost in
latency. The Orchestrator wins by being selective about *when* it pays that
cost rather than paying it every time: plain retrieval answers first, and only
escalates to the wiki agent when it reports its own context as insufficient.

The gap concentrates in the hard categories — comparative, relationship and
spanning questions, where the Orchestrator scores 4.80–4.90 against Vector
RAG's 3.80–4.00. Multi-document aggregation ("which X has the most Y") is the
shared weak point: no approach breaks 4.0.

Full methodology, per-category tables and an honest list of what didn't work:
[RAG_BENCHMARK_REPORT.md](RAG_BENCHMARK_REPORT.md).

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
| `orchestrator/` | **Vector RAG first, wiki agent on escalation.** Answers from retrieval unless it judges its own context insufficient. |
| `evaluation/` | LLM-as-judge. Retrieval scored by MRR/nDCG, answers by accuracy/completeness/relevance. Questions in `tests.jsonl`. |
| `app.py` / `wiki_app.py` | Gradio chat UIs for the vector RAG and wiki backends. |
| `evaluator.py` | Gradio dashboard A/B-ing the backends against each other. |

Run scripts from the repo root — modules import as packages (`implementation.answer`).

## Regenerating the wiki

```bash
python wiki_implementation/build_wiki.py   # knowledge-base/ -> wiki-vault/ (many LLM calls)
```

## Models

`gpt-4.1-nano` for chat/judging, `text-embedding-3-large` for embeddings, via
`litellm` or the `langchain-openai` wrappers. Swap the model strings at the top
of each `answer.py`.

## Credit

The knowledge base and the baseline vector RAG pipeline come from the `week5`
lab of [llm_engineering](https://github.com/ed-donner/llm_engineering). The
wiki agent, the orchestrator, the evaluation harness and the benchmark are
mine.
