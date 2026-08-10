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
routing_notes.md        category-level hints for which synthesis page answers which
                        kind of question - see "Routing notes" below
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

`routing_notes.md` is a short, hand-maintained list of "for this *kind* of
question, open this page first" rules, always inlined into `index.md` by
`write_index()` (so it's read on every question by every backend, no extra
retrieval step) - see it for the current rules.

Measured evidence for why this file exists: the agent answered aggregate
questions (revenue totals, salary/award lookups) correctly whenever it
happened to open the right synthesis page, and poorly otherwise - the content
was fine, the model just didn't reliably think to check there. A one-line
per-entity index summary can't fix that for a "shape of X across everything"
question; an explicit routing rule can.

- Every rule must describe a *category* of question ("revenue/pricing
  questions", "salary or award questions"), never a specific one ("who won
  the IIOTY award"). A rule that only helps one known question is memorizing
  a test, not routing - it belongs in the page itself, not here.
- Add or update a rule whenever a new synthesis page is added (see the
  Ingest workflow below) or an existing one's scope changes.
- Keep rules generic enough to survive the wiki changing shape - if a rule
  needs updating every time an unrelated page is added, it's too specific.

## Workflows

**Ingest** (new or updated source dropped into `../knowledge-base/`):
1. Read the source.
2. Create or update its entity page.
3. Update any page that references it (e.g. a new customer contract → add
   them to the relevant product's customer list; a new employee → note them
   on any team/org synthesis page).
4. Update `index.md`. If the new/updated page is a **synthesis page**, also
   add or update its entry in `routing_notes.md` - this is the step most
   likely to be forgotten, and a synthesis page nobody routes to is nearly
   as useless as one that doesn't exist.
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
