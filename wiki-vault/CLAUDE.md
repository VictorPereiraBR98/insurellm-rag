# Insurellm Wiki — Maintainer Guide

This vault is a persistent, LLM-maintained knowledge base about Insurellm (a
fictional insurance-tech company), built from the raw sources in
`../knowledge-base/`. You (the LLM working in this directory) own this layer
entirely — read, write, and cross-reference it freely. The user reads it,
you maintain it.

## Layers

- **Raw sources** — `../knowledge-base/{company,employees,products,contracts}/`.
  Immutable. Never edit these. Always re-read the original if a wiki page
  looks wrong or incomplete.
- **This wiki** — everything in this directory. Fully derived, fully owned
  by you. Regenerate or edit freely as long as facts trace back to a raw
  source.
- **This file** — the schema. Update it yourself when you and the user
  settle on a new convention.

## Layout

```
index.md              catalog of every page, grouped by category (includes routing_notes.md)
log.md                 append-only history of ingests/queries/lints
routing_notes.md        progressive-disclosure guide for choosing synthesis and
                        entity pages - see "Routing notes" below
company/               Insurellm-the-company pages (about, culture, careers, overview)
employees/             one page per employee (HR record)
products/               one page per product (8 products: Bizllm, Carllm, Claimllm,
                        Healthllm, Homellm, Lifellm, Markellm, Rellm)
customers/              one page per customer, derived from their contract
                        (title = customer name, not contract name)
synthesis/              cross-cutting pages that answer a "what's the shape of
                        X across everything" question (portfolio, customer base,
                        org structure). These are the payoff of the wiki over
                        raw retrieval — keep them current as entity pages change.
```

## Page conventions

Every page starts with YAML frontmatter:

```yaml
---
title: "Exact Title"
type: employee | product | customer | company | synthesis
tags: [a, b, c]
source: "relative/path/to/raw/source.md"   # omit for synthesis pages
---
```

- Use `[[Double Bracket Links]]` for every person, product, or customer
  named in a page, even if the target page doesn't exist yet — Obsidian
  resolves these once it does, and it's how the wiki's cross-references
  accumulate.
- Titles match the entity's name exactly (employee full name, product name,
  customer company name) so links resolve consistently across pages.
- Never state something a source doesn't support. If a synthesis page makes
  an inference (e.g. "roughly half the team is engineering"), say so as an
  inference, not a fact.

## Routing notes

`routing_notes.md` is a hand-maintained, factual summary of what each synthesis
page contains. It is inlined into `index.md` by `write_index()`. Retrieval limits
and agent behavior belong in the question-answering agent prompt, not in this
content guide or the index.

Measured evidence for why this file exists: the agent answered aggregate
questions (revenue totals, salary/award lookups) correctly whenever it
happened to open the right synthesis page, and poorly otherwise - the content
was fine, but the page summaries did not make each synthesis page's scope
obvious. A concise description of the synthesis pages makes their coverage
visible in the index.

- Keep descriptions factual and concise; do not put retrieval limits or agent
  behavior instructions in `routing_notes.md`.
- Whenever any wiki page is added, edited, or removed, review `routing_notes.md`
  and update its descriptions if synthesis-page coverage, scope, or links change.
  If the file changes, regenerate `index.md` so the inlined copy stays in sync.

## Workflows

**Ingest** (new or updated source dropped into `../knowledge-base/`):
1. Read the source.
2. Create or update its entity page.
3. Update any page that references it (e.g. a new customer contract → add
   them to the relevant product's customer list; a new employee → note them
   on any team/org synthesis page).
4. Review `routing_notes.md` for every wiki change. Add or update a route when
   synthesis coverage or scope changes, and refresh `index.md` whenever the
   routing guide changes.
5. Append an entry to `log.md`: `## [YYYY-MM-DD] ingest | <what>`.

Do this one source at a time when working interactively with the user —
they want to review as you go. The bulk build (see below) is the exception,
used once to bootstrap the wiki from a static, already-complete corpus.

**Query** (user asks a business question):
1. Read `index.md` first to find candidate pages — don't guess file paths.
2. Open only the pages you need; follow `[[links]]` when a page references
   something relevant.
3. Answer with citations (which wiki page, and which raw source it traces
   to).
4. If the answer is reusable (a comparison, an analysis), offer to file it
   back as a new page under `synthesis/` rather than letting it live only in
   chat.
5. Append an entry to `log.md`: `## [YYYY-MM-DD] query | <question>`.

**Lint** (periodic health check, on request):
- Orphan pages (nothing links to them).
- Contradictions between an entity page and a synthesis page that hasn't
  been refreshed.
- Entities mentioned repeatedly across pages but lacking their own page.
- Append an entry to `log.md`: `## [YYYY-MM-DD] lint | <findings>`.

## Regeneration

The initial bulk build (all pages, from all 76 raw sources in one pass) was
done by `../wiki_implementation/build_wiki.py`. It's a one-shot bootstrap
script for this static corpus — rerunning it overwrites pages wholesale, so
don't use it for incremental updates (its `main()` now refuses to run
without an explicit `--rebuild-from-scratch` flag, precisely to stop this
from happening by accident). For anything after the initial build, follow
the Ingest workflow above instead.
