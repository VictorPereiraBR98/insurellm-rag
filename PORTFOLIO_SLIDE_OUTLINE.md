# Insurellm RAG — Slide Outline

> Content plan for a short, diagram-led HTML portfolio case. Intended deck language: English, matching the repository. Keep each slide to one idea, a clear title, and a visual with short labels.

## Visual direction

- Use a 16:9 canvas and the reference deck's diagram-first approach: process flows, evidence cards, small interface mockups, and simple illustrations.
- Keep the case to **9 slides**. Use the concise format in the newer guide rather than reproducing the reference deck's longer, 19-slide walkthrough.
- Use the guide's neutral light background, near-black text, and green highlights. The supplied HTML uses yellow; carry forward its visual clarity, not that older palette.
- Keep labels short. Use green for selected paths and key results, black for the main outcome, and gray for background or comparison paths.
- Do not add security/governance claims: this project uses fictional data and does not implement a governance layer.
- Use only project-backed figures. Mark benchmark numbers as LLM-judged results from the August 7, 2026 run; do not imply human evaluation or a controlled single-variable experiment.

## Slide 1 — Cover

**Title:** RAG beyond vector search  
**Subtitle:** Comparing retrieval strategies over a synthetic insurance knowledge base  
**Presenter:** `[Your name]`

- **Visual:** A question bubble flows toward a set of linked source pages, then into one answer card.
- **Style:** Minimal cover; highlight “beyond vector search” in green.

## Slide 2 — The challenge: one question can span documents

- **Message:** A user may need facts scattered across product, contract, and employee records.
- **Visual:** Question bubble — “Who leads the product with the $10,000 Standard tier?” — points to three separate source cards: product pricing, customer contract, and employee profile.
- **Small labels:** `PRODUCT` · `CONTRACT` · `EMPLOYEE` · `ONE ANSWER`
- **Emphasis:** Show the evidence converging into one answer. Avoid claiming basic vector search can never retrieve multiple sources; the project measured it as weaker on cross-document categories.

## Slide 3 — A grounded answer, with its evidence

- **Message:** The system can connect a price fact to a related employee fact.
- **Visual:** A compact chat mockup asks, “Who is the technical lead for the product that costs $10,000/month for Standard Tier?” Answer card: “Robert Chen is the technical lead for Homellm, which costs $10,000/month for the Standard Tier.”
- **Evidence chips:** `Homellm product page` · `Greenstone contract` · `Robert Chen profile`
- **Small label:** `SPANNING QUESTION`
- **Source:** This is an item in the evaluation set; the benchmark report also notes a multi-hop case solved during orchestrator development.

## Slide 4 — A shared knowledge base

- **Message:** Every retrieval approach works over the same fictional company world.
- **Visual:** Four document stacks feeding a central knowledge-base icon.
- **Labels and counts:** `4 company` · `32 employees` · `8 products` · `32 contracts` → `76 source docs`
- **Optional detail:** A small second layer shows the linked wiki organizing entities into `company`, `products`, `employees`, `customers`, and `synthesis` pages.
- **Keep small:** Do not list example customer or employee names beyond the chat example.

## Slide 5 — Three ways to find evidence

- **Message:** The project compares different retrieval strategies, not just different prompts.
- **Visual:** Three horizontal lanes, each ending in an answer card:
  1. **Vector RAG:** split → embed → retrieve top 10 → answer.
  2. **Pro RAG:** LLM chunk → rewrite query → retrieve twice → rerank → answer.
  3. **Wiki agent:** read index → select linked pages → answer.
- **Small labels:** `Chroma` · `Embeddings` · `LLM reranking` · `Linked Markdown`
- **Footnote-sized note:** The evaluator also includes iterative wiki retrieval; its scores are not in the three-backend benchmark table.

## Slide 6 — Escalate only when context looks insufficient

- **Message:** The orchestrator starts with RAG and uses iterative wiki retrieval as a fallback.
- **Visual:** Flow diagram: `Question` → `Query expansion` → `Vector retrieval` → `Answer + sufficiency check`.
  - `Sufficient` → return answer.
  - `Not sufficient` → `Iterative wiki search` → `Combine evidence` → `Final answer`.
- **Measured route split:** `133 / 150 RAG only (89%)` and `17 / 150 escalated (11%)`.
- **Caution:** The sufficiency check can be confidently wrong; show a small open-question marker at the decision gate rather than presenting it as infallible.

## Slide 7 — Evaluate retrieval and answers separately

- **Message:** The project measures whether evidence was found and whether the answer was useful.
- **Visual:** Four-step pipeline: `150 questions / 7 categories` → `Run backend` → `Score retrieval + answer` → `Compare runs`.
- **Metric cards:**
  - Retrieval: `MRR` · `nDCG` · `keyword coverage`
  - Answer, LLM judge: `accuracy` · `completeness` · `relevance` (1–5)
- **Visual detail:** Use a small robot-as-judge illustration from the guide, labeled `LLM JUDGE`.
- **Footnote:** LLM-judged benchmark; not human-reviewed.

## Slide 8 — Quality improves, with a latency cost

- **Message:** The orchestrator scored highest overall, and also had the highest average latency.
- **Visual:** Two aligned comparisons for Vector RAG, Pro RAG, and Orchestrator: accuracy bars and latency dots/bars.
- **Show these values:**
  - Accuracy: `4.29` → `4.58` → `4.64 / 5`
  - Average latency: `1.40 s` → `4.25 s` → `8.60 s`
- **Callout:** On comparative, relationship, and spanning questions, the orchestrator scored `4.80–4.90 / 5`, compared with `3.80–4.00 / 5` for Vector RAG.
- **Cost note:** Only the orchestrator's cost was instrumented: blended average `$0.001307/question`. Do not chart estimated costs for the other two as measured values.
- **Source note:** Benchmark report, August 7, 2026; accuracy, completeness, and relevance were scored separately in the report. Keep the slide focused on accuracy and latency to avoid crowding.

## Slide 9 — What worked, what remains hard

- **Message:** Selective escalation helped on cross-document questions, but added latency and did not solve aggregation.
- **Visual:** A balanced two-column composition: green “Worked” card and neutral “Still hard” card.
- **Worked:** `Better cross-document scores` · `Only 11% escalated` · `Cost and path instrumentation`
- **Still hard:** `Holistic aggregation: 3.90 / 5` · `Sufficiency gate can miss errors` · `No full cost comparison`
- **Closing line:** “The next step is improving aggregation and validating the routing decision.”
- **Avoid:** Suggesting that the system is production-ready or evaluated on real insurance data.

## Source notes for the deck author

- Project overview and benchmark caveats: [`PORTFOLIO_OVERVIEW.md`](PORTFOLIO_OVERVIEW.md)
- Full methodology and result tables: [`RAG_BENCHMARK_REPORT.md`](RAG_BENCHMARK_REPORT.md)
- Question set: [`evaluation/tests.jsonl`](evaluation/tests.jsonl)
- Architecture entry points: `implementation/`, `pro_implementation/`, `wiki_implementation/`, and `orchestrator/`

This document is a slide-content brief only. It does not define final HTML, animations, or slide assets.
