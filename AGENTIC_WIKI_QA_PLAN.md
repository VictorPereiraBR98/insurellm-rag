# Progressive Disclosure Wiki QA Plan

## Goal

Build a low-latency, low-token question-answering agent that reads the existing `wiki-vault/` a few pages at a time. It will not use vector RAG, embeddings, or a chunk-retrieval index. A conditional lexical search may locate likely Markdown pages when the agent reports a fact as missing; the answer agent then reads the full page. The working assumption is that one to three documents in `wiki-vault/synthesis/` answer most questions; only a minority need entity pages or broader exploration.

Use the OpenAI Agents SDK (Python) for the agent workflow. Treat the current RAG implementation and older wiki implementation as legacy: do not reuse, integrate, benchmark against, or preserve their behavior as a dependency for this work. They are expected to be removed later. The wiki vault and evaluation question sets remain in scope.

## Request flow

1. **Read synthesis first.** The Wiki QA agent receives the question and a compact catalog of synthesis titles and scopes from the vault's index/routing notes. It starts with one page for a focused question, with at most two pages per round and four synthesis pages total over at most two rounds.
2. **Expand only when needed.** If the synthesis evidence does not support a complete answer, the agent names the missing facts and may open up to three additional relevant pages from `company/`, `products/`, `employees/`, or `customers/`, with at most two pages per call over at most three calls. For a named entity it starts with that entity's page.
3. **Check completeness before responding.** A Completeness Checker receives the question, draft, evidence, and unread-page catalog. If the answer says a requested fact is unavailable or unsupported, the checker first searches wiki Markdown with bounded literal keyword search. Search results are paths and matching lines used to select source pages, not final-answer evidence.
4. **Recover beyond the first search.** If keyword search has no useful match, the checker reasons from the page catalog and reads up to five likely pages. If either discovery route finds supporting evidence, pass those full pages to the answer agent for one repair pass, then run a final checker without discovery tools. If no evidence is found, retain a careful unavailable/partial answer; do not start an unrestricted crawl.
5. **Return traceable results.** Include concise wiki page citations. Preserve pages read, discovery queries and matches, recovery decisions, checker results, and usage/latency metadata for evaluation and debugging.

```text
Question
   |
   v
Wiki QA agent -- 1 page by default; up to 2 per round, 4 total
   | enough?                         | missing facts?
   |                                  v
   |                         up to 2 per round, 3 entity pages total
   |                                  |
   +-------------------- draft answer
                              |
                              v
                    Completeness Checker
                      | complete | unavailable / missing evidence
                      |          v
                      |   Keyword search over wiki-vault
                      |          | hit | no useful hit
                      |          v     v
                      |     Read likely source page(s)
                      |          | evidence? | no evidence
                      |          v           v
                      |   One answer repair    Careful partial answer
                      |          |
                      +----- Final checker
                                 |
                              Respond
```

## Design constraints

- **Page limits:** cap synthesis at two pages per round/four total over two rounds; cap entity expansion at two per call/three total over three calls. Enforce limits in application code, not only in prompts.
- **Progressive disclosure:** show titles and short scope descriptions before page contents. Use a read-only file tool rooted at `wiki-vault/`, validate paths, and avoid loading the full vault into context.
- **Low overhead:** keep tool results and structured outputs compact, avoid repeating the index and pages already read, and use a small checker prompt. Make model and reasoning settings configurable.
- **Grounding:** answer from pages opened during the run, cite those pages, and do not fill evidence gaps from model memory.
- **Bounded recovery:** checker search runs only when a fact is missing/unavailable; if needed, the checker can read at most five new pages, followed by one answer repair and one final check. Do not create recursive recovery loops.
- **Vault conventions:** keep agent instructions in the implementation; keep `routing_notes.md` factual and follow `wiki-vault/CLAUDE.md` for vault changes.
- **Legacy isolation:** no dependency on `implementation/`, `pro_implementation/`, `orchestrator/`, or the older `wiki_implementation/` code. New work should remain separable so those legacy directories can be discarded later.

## OpenAI Platform development workflow

- Keep the production workflow and tools implemented in the Agents SDK application, with prompts/instructions stored in version-controlled project files.
- Provide a small developer entry point that runs one question through the actual SDK workflow, including local wiki file tools and conditional checker discovery. Each run should emit the SDK trace so the developer can inspect agent/model calls, tool calls, handoffs, and timing in the OpenAI Platform Logs/Agents trace viewer.
- Keep prompts easy to copy or replay in the OpenAI Chat Playground for quick instruction/model experiments. Treat Playground prompt experiments as a prompt-tuning aid; the end-to-end workflow with local Python file tools is run by the SDK app and inspected through its Platform trace.
- Do not base the plan on OpenAI Agent Builder as the runnable workflow surface: the current OpenAI documentation marks Agent Builder retired as of November 30, 2026. The supported project path is the Agents SDK plus Platform traces.
- Document the exact local command, API key/project setup, trace location, and how to run one question versus a test set.

## Evaluation plan

Use `evaluation/short_tests.jsonl` as the default regular evaluation set. Keep `evaluation/tests.jsonl` available as the larger, opt-in evaluation set.

- Update the evaluation loader/runner to accept a dataset path or named set, defaulting to `short_tests.jsonl`; allow an explicit option to run `tests.jsonl`.
- Reuse each record's `question`, `reference_answer`, `keywords`, and `category`. Score answer accuracy, completeness, and relevance against the reference answer. For this non-RAG agent, report page-use/keyword coverage as evidence diagnostics rather than vector retrieval MRR/nDCG.
- Track latency, model calls, token usage where available, synthesis/entity/recovery pages opened, checker searches and matches, repair decisions, and recovery rate.
- Run the short set during regular development. Run the full set for broader milestone comparisons or before changing defaults.
- Inspect SDK traces for failures and convert useful findings into repeatable evaluation cases or acceptance checks.

## Implementation outline

1. Add a standalone progressive-disclosure agent module using the OpenAI Agents SDK and narrow, read-only wiki tools. It must not import or call legacy RAG/wiki backends.
2. Define structured outputs for the expansion decision and completeness result. Enforce page caps, prevent duplicate reads, and retain compact per-question run metadata.
3. Give the checker a bounded local keyword-search tool and a five-page discovery reader. Use discovered pages for one evidence-backed answer repair pass; do not depend on legacy retrieval code.
4. Add a developer command for an individual SDK run and Platform trace inspection. Keep prompt text/configuration accessible for Playground prompt experiments.
5. Adapt `evaluation/` to evaluate this agent with `short_tests.jsonl` as the default and `tests.jsonl` as the explicit full set. Remove retrieval-only assumptions from the new evaluation path while leaving legacy code alone until its planned removal.
6. Document setup, evaluation commands, metrics, and the Platform trace/Playground workflow.

## Acceptance criteria

- Focused questions start with one synthesis page, may continue in a targeted round, and common questions avoid checker discovery.
- Questions needing specific entity details can read no more than three additional pages before checker discovery can inspect up to five more pages.
- Every user-facing answer passes the Completeness Checker and cites supporting wiki pages; unavailable claims trigger bounded discovery and any unresolved gaps remain explicit.
- `short_tests.jsonl` runs by default; `tests.jsonl` can be selected explicitly.
- Evaluation reports answer quality, latency, tokens/calls where available, page usage, and checker recovery rate without requiring vector retrieval metrics.
- A developer can run an actual SDK workflow locally and inspect its trace in the OpenAI Platform. Prompt/model experiments can be performed in Chat Playground, with the distinction from end-to-end local-tool execution documented.
- The new backend works without importing legacy RAG or older wiki implementation modules.

## Out of scope for the first version

- Preserving or improving the legacy RAG and older wiki implementations; they will be discarded later.
- Embeddings, vector stores, semantic retrieval, or a new retrieval index.
- Editing wiki-vault content while answering questions.
- Unlimited page exploration or recursive checker/recovery cycles.
