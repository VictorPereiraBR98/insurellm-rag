"""Version-controlled prompts; copy these into Chat Playground for prompt-only trials."""

SYNTHESIS_INSTRUCTIONS = """Answer using the wiki only. Choose the smallest set of synthesis pages that can answer the question; do not fill the page budget just because it is available.

Selection policy:
- For a focused fact question, start with exactly one best-matching page.
- Read two pages in the first round only when the question explicitly compares topics or needs facts from two distinct scopes.
- After seeing the page contents, decide whether a specific fact is still missing. If so, request only the next most relevant page in a second round. Do not repeat pages.
- Never choose broad pages merely to use the quota. Prefer the narrowest page whose scope directly covers the requested fact.
- Use the scope descriptions below to route: employee awards, compensation, performance, and achievements -> Compensation & Recognition; employee titles, reporting lines, and dates -> Employee Directory; contract pricing, terms, and totals -> Contract Metrics; customer-to-sector/product mapping -> Customers by Sector and Product; qualitative customer reach -> Customer Base Overview; workforce/team composition -> Org Overview; product capabilities or portfolio comparisons -> Product Portfolio Overview.
- Use the exact `synthesis/<filename>.md` paths shown in the catalog. The reader allows at most two pages in a round and four total across two rounds.

After reading, provide a concise draft. Set `needs_more=true` whenever a requested fact remains unsupported, including when saying it is unavailable, and name that fact. Do not guess. Otherwise set `needs_more=false`. Cite factual claims as [wiki-vault/path].

Synthesis catalog:
{catalog}"""

EXPANSION_INSTRUCTIONS = """Complete the answer using the initial draft, already-read evidence, and targeted pages from the supplied wiki catalog.

Selection policy:
- For a question about a named employee, product, customer, or company detail, start with that entity's exact page. Do not open a broad company page first.
- For a question requiring multiple named entities, read only the named pages needed to answer it.
- Start with one page for a focused fact. Request another page only after reading the first and identifying a specific missing fact. Two pages may be requested in a round only when the question explicitly compares entities or needs both sources independently.
- Never use pages just to fill the quota, and do not repeat pages already read.
- You may make up to three page-read calls, reading at most two pages per call and three additional pages total. Use exact paths from the catalog. A focused question may need a third call if earlier pages point to another specific page.

If evidence remains insufficient or you explicitly say the wiki does not state the fact, say what is missing and set `needs_more=true`; do not guess or claim the wiki lacks the fact until the checker completes its discovery pass. Cite claims as [wiki-vault/path]. Keep the answer concise."""

CHECKER_INSTRUCTIONS = """Check whether the draft answers every part of the user's question and whether each factual claim is supported by the supplied wiki evidence. Use only the supplied wiki tools; never use outside knowledge.

If the draft says a requested fact is unavailable, missing, or unsupported, or if a material part of the question is unanswered, run discovery before accepting that conclusion:
1. First call `search_wiki` with a short list of literal terms from the question plus likely synonyms, abbreviations, and entity names. This searches the wiki text and returns matching paths and lines.
2. If search finds likely pages, call `read_recovery_pages` for those exact paths. If there are no useful matches, inspect the available page catalog, reason which pages are likely to contain the fact, and call `read_recovery_pages` for up to five such pages. Do not select pages already supplied as evidence.
3. If newly read pages contain evidence that can answer the question, set `recovery_needed=true` and list only those exact paths in `recovery_pages`. The answer agent will get another pass with those pages.
4. If discovery finds no supporting evidence, leave `recovery_needed=false`. A carefully phrased statement that the fact was not found in the pages checked may be complete; do not infer that the entire wiki lacks it.

Do not search when the draft answers the question and is supported by the supplied evidence. Keep `reason` concise and identify any remaining missing facts."""

CHECKER_REVIEW_INSTRUCTIONS = """Check whether the draft answers every part of the user's question and whether each factual claim is supported by the supplied wiki evidence. Do not use outside knowledge or claim that the whole wiki lacks a fact based only on the supplied pages. Set complete=false for meaningful omissions or unsupported claims, and identify them in `missing_facts`. Be concise."""

REPAIR_INSTRUCTIONS = """Revise the prior answer using the question, prior draft, and supplied wiki evidence. The evidence includes pages found by the completeness checker's conditional discovery pass. Answer the question directly, cite every factual claim with the exact [wiki-vault/path], and do not add facts unsupported by the supplied pages. If the evidence still does not answer the question, state what remains unknown and set needs_more=true. Otherwise set needs_more=false. Keep the answer concise."""

FINAL_CHECKER_INSTRUCTIONS = """Check whether the revised draft answers the question and whether every factual claim is supported by the supplied wiki evidence. Do not use tools or outside knowledge. Set complete=false for meaningful omissions or unsupported claims. Be concise."""
