# Onboarding: Insurellm RAG

Welcome! This document explains the project from scratch, assuming you've never
touched code before. It covers what the project does, how the folders and files
fit together, and exact step-by-step commands to run it yourself.

> **This file is a living document.** The project will change over time — new
> files, new folders, new pipelines. If something here stops matching reality,
> that's a sign this file needs an update, not that you're doing something wrong.

---

## 1. What is this project, in plain English?

Insurellm is a **made-up insurance company** used as a test subject. Someone
wrote about 76 documents about it — company info, employee HR records, product
descriptions, customer contracts — and put them in the `knowledge-base/`
folder as plain text files.

This project builds a **chatbot** that can answer questions about that company
("Who is the CTO?", "What does Carllm do?", "What's in GreenValley Insurance's
contract?") by reading those documents and using an AI language model (like
the one behind ChatGPT) to compose an answer.

The interesting part: this project doesn't do that just *one* way. It builds
**three different techniques** for the same job, side by side, plus a scoring
system to measure which one actually answers better. That's the whole point of
the repo — it's a testbed for comparing approaches, not just a single chatbot.

### The core idea: RAG

The technique behind all three approaches is called **RAG** — Retrieval
Augmented Generation. Think of it like an **open-book exam**:

- A plain AI chatbot (no RAG) answers from memory alone — it might guess,
  hallucinate, or simply not know anything about a fictional company like
  Insurellm.
- A **RAG** chatbot is handed the "textbook" (the knowledge-base documents) at
  question time. It first **finds** the few pages that look relevant to the
  question, then **hands those pages to the AI** and says "answer using only
  this." That's the two-step RAG dance: **retrieve**, then **generate**.

Everything else in this project is variations on *how the "retrieve" step
works.*

### A short glossary (refer back to this as you read on)

| Term | Plain-English meaning |
|---|---|
| **LLM** (Large Language Model) | The AI model that reads text and writes answers — e.g. GPT-4. This project uses OpenAI's models. |
| **Embedding** | A way of converting a piece of text into a list of numbers (a "coordinate in meaning-space") such that texts with similar *meaning* end up with similar numbers — even if they don't share any exact words. |
| **Vector database** | A specialized storage system that holds those number-lists and can quickly answer "which stored item's numbers are closest to this new one?" — i.e., search by meaning instead of by exact keyword. |
| **Chunking** | Cutting long documents into smaller pieces before storing them, because embeddings and LLMs work best on short, focused snippets rather than entire files. |
| **Retrieval** | The step where the system searches for the most relevant chunks/pages for a given question. |
| **Wikilink** | An Obsidian-style link like `[[Page Name]]` used inside markdown notes to connect one page to another, forming a web of cross-references. |

---

## 2. Folder structure — what lives where

```
insurellm-rag/
├── knowledge-base/         ← THE SOURCE OF TRUTH. 76 raw documents. Never generated, never overwritten.
│   ├── company/             (4 files: about, careers, culture, overview)
│   ├── employees/           (32 files: one HR profile per employee)
│   ├── products/             (8 files: one per Insurellm product)
│   └── contracts/            (32 files: one per customer contract)
│
├── implementation/          ← Pipeline #1: "Basic Vector RAG"
│   ├── ingest.py             builds the vector database
│   └── answer.py             answers questions using it
│
├── pro_implementation/      ← Pipeline #2: "Advanced RAG" (smarter, slower, pricier)
│   ├── ingest.py             builds a smarter vector database
│   └── answer.py             answers questions with extra reasoning steps
│
├── wiki_implementation/     ← Pipeline #3: "Wiki Agent" — build + maintenance scripts
│   ├── build_wiki.py         one-time bootstrap: knowledge-base/ → wiki-vault/
│   ├── answer.py             answers questions by browsing the wiki (no vector DB!)
│   ├── graph_data.py         exports the wiki's link structure as JSON (for visualization)
│   ├── patch_company_hub.py  one-off historical fix script
│   └── relink_synthesis.py   one-off historical fix script
│
├── wiki-vault/              ← OUTPUT of wiki_implementation/build_wiki.py. An Obsidian-style
│   │                          wiki: one markdown page per entity, cross-linked with [[links]].
│   ├── company/, products/, employees/, customers/, synthesis/
│   ├── index.md              catalog of every page (the wiki agent reads this first)
│   ├── log.md                 append-only history of what changed and when
│   └── CLAUDE.md              the "schema" — rules for how the wiki should be maintained
│
├── evaluation/              ← The question bank + scoring logic
│   ├── tests.jsonl            test questions, each with expected keywords + a reference answer
│   ├── test.py                 loads tests.jsonl into a usable format
│   └── eval.py                  scores retrieval (did it find the right chunk?) and answers
│                                  (is the generated answer accurate/complete/relevant?)
│
├── app.py                   ← THE MAIN CHATBOT. A web page you chat with. Uses implementation/ only.
├── wiki_app.py               ← WIKI AGENT CHATBOT + instrumentation panel (pages read, context size,
│                                per-question cost, Obsidian-style graph of the pages used).
├── evaluator.py              ← Evaluation dashboard for five selectable backends + saved-run comparisons.
├── pyproject.toml            ← the project's "shopping list" of required software packages
├── .env.example               ← template for your secret API key file
└── vector_db/, preprocessed_db/ (created when you run ingest scripts — not checked into git)
```

**Rule of thumb:** everything in `knowledge-base/` is hand-written and permanent.
Everything else in `vector_db/`, `preprocessed_db/`, and `wiki-vault/` is
**generated** from it by running a script. If a generated folder looks wrong,
the fix is usually "re-run the script that built it," not "hand-edit it."

---

## 3. The core pipelines, explained

### Pipeline 1 — Basic Vector RAG (`implementation/`)

This is the simplest, cheapest, default approach — the one actually wired up
to the main chatbot (`app.py`).

```
knowledge-base/*.md
      │
      ▼
implementation/ingest.py   →  splits every document into 500-character chunks
      │                        (with 200 characters of overlap between chunks)
      │                     →  converts each chunk into an embedding
      │                        (model: text-embedding-3-large)
      ▼
vector_db/                 ←  a Chroma vector database, saved to disk
      │
      ▼
implementation/answer.py   →  takes your question, embeds it too, finds the
      │                        10 most similar chunks in vector_db/
      │                     →  hands those 10 chunks + your question to an LLM
      │                        (model: gpt-4.1-nano)
      ▼
   an answer, plus the list of source chunks used
      │
      ▼
    app.py                 →  the Gradio chat window you actually see and use
```

**Analogy:** this is like highlighting the 10 most similar-sounding paragraphs
across all 76 documents (by "vibe," not exact words), then asking a friend to
read just those 10 paragraphs and answer your question.

### Pipeline 2 — Advanced RAG (`pro_implementation/`)

Same idea, four upgrades layered on top, aimed at better accuracy at the cost
of more LLM calls (slower, pricier per question):

1. **Smarter chunking at ingest time** — instead of blindly cutting every 500
   characters, an LLM reads each document and decides where the natural
   breakpoints are, writing a headline + summary for each chunk.
2. **Query rewriting** — your question gets rephrased by an LLM into a short,
   search-optimized version before it's used to search.
3. **Double retrieval** — it searches using *both* your original question and
   the rewritten one, then merges the results, to catch cases where rephrasing
   surfaces different chunks.
4. **Re-ranking** — instead of trusting raw similarity-score order, an LLM
   reads the top 20 candidate chunks and re-orders them by actual relevance
   before picking the final 10.

```
knowledge-base/*.md → pro_implementation/ingest.py → preprocessed_db/
                                                            │
question → rewrite → search (x2) → merge → re-rank → top 10 → answer
```

**Analogy:** basic RAG is a keyword search; this is a research assistant who
double-checks their search terms, searches twice, and re-reads the shortlist
before deciding what's actually useful.

The current `pro_implementation/answer.py` uses `openai/gpt-4.1-nano` through
LiteLLM. The benchmark report says an earlier intended Groq model was not used
because no Groq key was configured; the checked-in implementation now runs on
OpenAI. Its separate index is built at `preprocessed_db/` by
`pro_implementation/ingest.py`.

### Pipeline 3 — Wiki Agent (`wiki_implementation/` + `wiki-vault/`)

This one throws out the vector database entirely. Instead, it pre-organizes
the knowledge base into a **wiki** (once, ahead of time), then lets the LLM
browse it like a person would.

```
ONE-TIME BUILD (run rarely, overwrites everything):
knowledge-base/*.md → wiki_implementation/build_wiki.py → wiki-vault/
                                                            (one markdown page
                                                            per company/product/
                                                            employee/customer,
                                                            plus 3 "synthesis"
                                                            pages that summarize
                                                            across all of them,
                                                            all cross-linked with
                                                            [[wikilinks]])

EVERY QUESTION:
question → wiki_implementation/answer.py
              → LLM reads wiki-vault/index.md (the table of contents)
              → LLM decides which specific pages are worth opening
              → LLM reads those pages
              → LLM writes the answer
```

**Analogy:** basic RAG is a metal detector sweeping for similar-sounding
paragraphs. The wiki agent is a person who's handed a table of contents and
uses judgment to decide "the answer to this is probably on the Carllm page and
the DriveSmart Insurance page" — then goes and reads exactly those two pages.

The wiki itself (`wiki-vault/`) is designed to be read and maintained like a
real wiki, following the rules in `wiki-vault/CLAUDE.md`:
- **Ingest**: when a new source document appears, add/update its page,
  update anything that references it, and log the change.
- **Query**: read `index.md` first, follow `[[links]]` as needed, cite sources.
- **Lint**: periodically check for orphan pages or stale synthesis pages.

`build_wiki.py` is explicitly a **one-shot bootstrap** — rerunning it
overwrites the whole vault. `patch_company_hub.py` and `relink_synthesis.py`
were one-off fixes applied after the initial build (see `wiki-vault/log.md`
for the history) — you generally won't need to run those again.

`graph_data.py` is a side tool: it reads all the `[[wikilinks]]` in the vault
and exports the whole link structure as `wiki_implementation/graph_data.json`
(nodes = pages, links = who references whom). Nothing in this repo currently
*displays* that JSON — see "What could be connected" below.

Two additional backends are available in the evaluation dashboard:

- **Iterative Wiki Agent** (`wiki_implementation/answer_iterative.py`) plans
  which pages to read, critiques the retrieved pages for missing information,
  and can make up to three retrieval rounds. It uses the same checked-in wiki
  as the single-pass Wiki Agent.
- **Orchestrator** (`orchestrator/answer.py`) expands the query and tries
  vector RAG first. If its answer step judges the retrieved context insufficient,
  it asks the iterative Wiki Agent to retrieve more pages, then composes a final
  answer from both sets of context. It uses both `vector_db/` and `wiki-vault/`.

### The evaluation harness (`evaluation/` + `evaluator.py`)

This is how you tell whether one pipeline is actually better than another,
instead of guessing.

- `evaluation/tests.jsonl` is a list of test questions. Each one has: the
  question text, a list of `keywords` that should appear in whatever gets
  retrieved, a `reference_answer` (the ideal answer), and a `category`.
- `evaluation/eval.py` runs a pipeline's `fetch_context()` / `answer_question()`
  functions against every test question and scores two separate things:
  - **Retrieval quality**: did the right chunk/page get found, and how highly
    ranked was it? (Metrics: **MRR**, **nDCG**, keyword coverage %.)
  - **Answer quality**: an LLM acts as a judge, comparing the generated answer
    to the reference answer and scoring **accuracy**, **completeness**, and
    **relevance** on a 1–5 scale, with written feedback.
- `evaluator.py` is a visual dashboard (a second, separate web page) with five
  selectable backends: **Vector RAG**, **Pro RAG (agentic)**, **Wiki Agent**,
  **Wiki Agent (iterative)**, and **Orchestrator (RAG + Wiki fallback)**. It
  runs retrieval and answer evaluations separately, displays color-coded
  scores, and can compare saved answer-evaluation logs from multiple runs.
  A run of 150 tests can hit OpenAI's per-minute
  token limit, so failures are tolerated: any test that errors is skipped, the
  averages cover only the tests that scored, and the dashboard shows an amber
  "Partial results: N of 150 scored" banner with a breakdown by error type
  (full messages go to the terminal). Losing one API call no longer discards
  the whole run.

---

## 4. What's connected today, and what could be connected

```
                     ┌────────────┐
   TODAY:            │   app.py   │ ── the chatbot people actually use
                     └─────┬──────┘
                           │ imports
                           ▼
              implementation/answer.py  ──reads──►  vector_db/
                                                       ▲
                                          implementation/ingest.py (builds it)


                  ┌────────────────────────┐
                  │ evaluator.py           │
                  │ five selectable backends│
                  └────────────────────────┘
                    │       │       │       │       │
              Vector RAG  Pro RAG   Wiki  Wiki iterative  Orchestrator
                 │          │        │        │              │
             vector_db/ preprocessed_db/ wiki-vault/ wiki-vault/ vector_db/ + wiki-vault/


              evaluation/eval.py  ── reusable scoring engine; defaults to
                                      implementation/answer.py, but its
                                      functions accept ANY backend's
                                      fetch_context/answer_question as
                                      an argument.
```

The **chat apps** and **evaluation dashboard** have different backend wiring:

- `app.py` uses Vector RAG. `wiki_app.py` uses the Wiki Agent and shows its
  retrieval instrumentation. The Pro RAG, iterative wiki, and orchestrator
  backends are currently available through the evaluation dashboard, not
  separate chat apps.
- `evaluator.py` registers all five backends in its `BACKENDS` dictionary.
  Pro RAG requires its own `preprocessed_db/`, so build that index before
  evaluating it. The other vector-based backends use `vector_db/`; wiki-based
  backends use the checked-in `wiki-vault/`.
- `wiki_implementation/graph_data.py` exports wiki links to JSON. The wiki
  chat app renders a graph for pages opened in a conversation; the exported
  `graph_data.json` itself is not used by the evaluator.

---

## 5. How to run everything — step by step

These steps assume you're starting from nothing. Every command should be
typed into a terminal (on Windows, use **PowerShell**, which you can open by
searching "PowerShell" in the Start menu).

### Step 0 — One-time setup

1. **Install Python 3.11 or newer.**
   Check if you already have it by opening PowerShell and running:
   ```powershell
   python --version
   ```
   If it prints `Python 3.11.x` or higher, skip to step 2. Otherwise download
   it from [python.org/downloads](https://www.python.org/downloads/) and
   install it (check the box that says "Add Python to PATH" during install).

2. **Install `uv`** — the tool this project uses to install its dependencies
   and run its code, without you needing to manually manage a Python virtual
   environment. In PowerShell:
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
   Close and reopen PowerShell afterward so it recognizes the new `uv` command.

3. **Get an OpenAI API key.** Go to
   [platform.openai.com/api-keys](https://platform.openai.com/api-keys),
   sign up/log in, and create a new key (it looks like `sk-...`). You'll need
   to add a small amount of billing credit to your OpenAI account — every
   script below makes real API calls that cost real (small) amounts of money.

4. **Open the project folder in your terminal.** In PowerShell:
   ```powershell
   cd "c:\Users\victo\Personal Projects\insurellm-rag"
   ```

### Step 1 — Install the project's dependencies

```powershell
uv sync
```
**What happens:** `uv` reads the "shopping list" in `pyproject.toml` and
downloads/installs every package the project needs (Gradio for the chat UI,
Chroma for the vector database, LangChain and OpenAI libraries, etc.) into a
private folder called `.venv/` inside the project. This only needs to be run
once (or again later if the shopping list changes).

### Step 2 — Add your API key

```powershell
copy .env.example .env
notepad .env
```
In Notepad, replace `sk-...` with your real OpenAI key, save, and close.
This `.env` file is your private secret — it's listed in `.gitignore` so it
never gets accidentally shared or committed.

### Step 3 — Build the basic vector database

```powershell
uv run python implementation/ingest.py
```
**What happens:** this reads all 76 files in `knowledge-base/`, cuts them
into ~500-character chunks, sends each chunk to OpenAI to get its embedding,
and saves everything into a new `vector_db/` folder. It takes about a minute
and costs a few cents. You'll see progress output and a final summary of how
many chunks/vectors were created. **You only need to do this once** — re-run
it only if you change the files inside `knowledge-base/`.

### Step 4 — Run the chatbot

```powershell
uv run python app.py
```
**What happens:** a local web server starts, and your default browser opens
automatically to `http://localhost:7860`, showing a two-column chat page: your
conversation on the left, and the source documents used to answer each
question on the right. Type a question like "Who is the CTO of Insurellm?"
and press Enter. To stop the server, go back to the PowerShell window and
press `Ctrl+C`.

That's the minimum path to a working chatbot. Everything below is optional,
deeper exploration.

### Step 5 (optional) — Try the Advanced RAG pipeline

```powershell
uv run python pro_implementation/ingest.py
```
This builds a second, separate database at `preprocessed_db/` using the
smarter LLM-driven chunking described in section 3. The Pro RAG backend in
`evaluator.py` uses this database, so build it before selecting that backend.

### Step 6 (optional) — Build/rebuild the wiki

```powershell
uv run python wiki_implementation/build_wiki.py
```
**What happens:** reads all 76 knowledge-base files and generates ~80
cross-linked markdown pages into `wiki-vault/` (this makes many LLM calls —
expect it to take a few minutes and cost more than Step 3). ⚠️ The vault
already exists and is checked into this repo — rerunning this script
**overwrites it wholesale**. Only do this if you intend to regenerate the
wiki from scratch; for smaller updates, follow the "Ingest" workflow
described in `wiki-vault/CLAUDE.md` instead.

### Step 6b (optional) — Chat with the wiki agent and watch what it reads

```powershell
uv run python wiki_app.py
```
**What happens:** same two-column chat layout as `app.py`, but backed by the Wiki
Agent instead of the vector database, and the right column shows per-question
instrumentation instead of raw context: which wiki pages were opened (with
character counts), the total characters fed into the LLM's context, the token
count and USD cost of both LLM calls, and a graph of the opened pages plus the
pages they link to — colour-coded by page type, the same node/link data
`graph_data.py` exports. Full page text is in the collapsed accordion below.

Run `uv run python test_wiki_app.py` to sanity-check the graph rendering — it
reads `wiki-vault/` only and makes no API calls, so it's free and instant.

### Step 7 (optional) — Compare pipelines side by side

```powershell
uv run python evaluator.py
```
**What happens:** opens the evaluation dashboard (again at `http://localhost:7860`
— close the chatbot from Step 4 first, or Gradio will pick a different port
like `7861` and print it in the terminal). Choose one of the five backends and
run retrieval or answer evaluation. The dashboard also lets you select saved
answer logs and generate a comparison report. Build `preprocessed_db/` first
if you plan to evaluate Pro RAG. Scores are color-coded green/orange/red. If
some tests error out, the dashboard shows partial results and the failure types.

Run `uv run python test_evaluator.py` to sanity-check that failure handling —
it fault-injects a failing backend, so it makes no API calls and costs nothing.

### Step 8 (optional) — Score a single test question from the terminal

```powershell
uv run python evaluation/eval.py 0
```
Runs just the first question (index `0`) in `evaluation/tests.jsonl` and
prints its retrieval and answer scores directly in the terminal — useful for
quickly checking one case without opening the dashboard.

---

## 6. Keeping this guide current

Whenever the project gains a new pipeline, folder, or script — or an existing
one changes its models, inputs, or outputs — update the relevant section
above rather than leaving it to drift. Treat this file the same way the wiki
treats `wiki-vault/CLAUDE.md`: it's the map, and a stale map is worse than no
map at all.
