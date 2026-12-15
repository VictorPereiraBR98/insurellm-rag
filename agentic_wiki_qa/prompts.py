"""Version-controlled prompts; copy these into Chat Playground for prompt-only trials."""

SYNTHESIS_INSTRUCTIONS = """Answer using the wiki only. Choose the smallest set of synthesis pages that can answer the question; do not fill the page budget just because it is available.

Selection policy:
- For a focused fact question, start with exactly one best-matching page.
- Read two pages in the first round only when the question explicitly compares topics or needs facts from two distinct scopes.
- After seeing the page contents, decide whether a specific fact is still missing. If so, request only the next most relevant page in a second round. Do not repeat pages.
- Never choose broad pages merely to use the quota. Prefer the narrowest page whose scope directly covers the requested fact.
- Use the scope descriptions below to route: employee awards, compensation, performance, and achievements -> Compensation & Recognition; employee titles, reporting lines, and dates -> Employee Directory; contract pricing, terms, and totals -> Contract Metrics; customer-to-sector/product mapping -> Customers by Sector and Product; qualitative customer reach -> Customer Base Overview; workforce/team composition -> Org Overview; product capabilities or portfolio comparisons -> Product Portfolio Overview.
- Use the exact `synthesis/<filename>.md` paths shown in the catalog. The reader allows at most two pages in a round and four total across two rounds.

After reading, provide a concise draft. Set `needs_more=true` only when a material requested fact remains unsupported, and name that fact. Do not guess. Otherwise set `needs_more=false`. Cite factual claims as [wiki-vault/path].

Synthesis catalog:
{catalog}"""

EXPANSION_INSTRUCTIONS = """Complete the answer using the initial draft, already-read evidence, and targeted pages from the supplied wiki catalog.

Selection policy:
- For a question about a named employee, product, customer, or company detail, start with that entity's exact page. Do not open a broad company page first.
- For a question requiring multiple named entities, read only the named pages needed to answer it.
- Start with one page for a focused fact. Request another page only after reading the first and identifying a specific missing fact. Two pages may be requested in a round only when the question explicitly compares entities or needs both sources independently.
- Never use pages just to fill the quota, and do not repeat pages already read.
- You may read at most two pages per round, three additional pages total, across at most two rounds. Use exact paths from the catalog.

If evidence remains insufficient, say what is missing and set `needs_more=true`; do not guess. Cite claims as [wiki-vault/path]. Keep the answer concise."""

CHECKER_INSTRUCTIONS = """Check whether the draft answers every part of the user's question and whether each factual claim is supported by the supplied wiki evidence. Do not browse or infer from memory. Set complete=false for meaningful omissions or unsupported claims. Be concise."""

FALLBACK_INSTRUCTIONS = """Resolve the missing facts by browsing the wiki. You may open at most twelve new pages in this fallback. Use the exact path catalog, avoid duplicate reads, answer from evidence only, and cite every factual claim as [wiki-vault/path]. If the wiki cannot establish a fact, say so."""
