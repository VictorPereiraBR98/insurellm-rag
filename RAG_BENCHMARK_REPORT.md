# RAG Architecture Benchmark — Insurellm Knowledge Base

Three retrieval approaches evaluated against the same 150 questions across 7
categories, judged by a consistent LLM-as-judge rubric (`gpt-4.1-nano`, 1–5
scale on accuracy/completeness/relevance). Full run: 2026-08-07.

| | **Vector RAG** | **Pro RAG (agentic)** | **Orchestrator (RAG + Wiki fallback)** |
|---|---|---|---|
| Accuracy | 4.29/5 | 4.58/5 | **4.64/5** |
| Completeness | 4.05/5 | 4.30/5 | **4.33/5** |
| Relevance | 4.65/5 | 4.79/5 | **4.89/5** |
| Avg. latency | **1.40s** | 4.25s | 8.60s |
| Avg. cost / question | not measured | not measured | $0.001307 |

Raw logs: `evaluation/logs/20260807-090744_vector_rag_answers.jsonl`,
`20260807-091447_pro_rag_(agentic)_answers.jsonl`,
`20260807-092852_orchestrator_(rag_+_wiki_fallback)_answers.jsonl`.

**One-line verdict:** each added layer of sophistication bought real accuracy,
at a real and increasing cost in latency — the Orchestrator wins by being
selective about *when* it pays that cost rather than paying it every time.

---

## Per-category accuracy

| Category | Vector RAG | Pro RAG (agentic) | Orchestrator |
|---|---|---|---|
| direct_fact | 4.54 | **4.84** | 4.66 |
| temporal | 4.50 | **4.80** | 4.75 |
| numerical | **4.50** | **4.50** | 4.20 |
| comparative | 3.80 | 4.30 | **4.90** |
| relationship | 4.00 | 4.50 | **4.90** |
| spanning | 3.95 | 4.20 | **4.80** |
| holistic | 3.40 | 3.50 | **3.90** |

Read top-to-bottom: the first four categories were already handled well by
plain retrieval — the gains there are modest. The bottom three (relationship,
spanning, holistic) are where this project's effort concentrated, and where
the gap between approaches is largest. Holistic (multi-document aggregation:
totals, counts, "which X has the most Y") is the one category where *no*
approach breaks 4.0 — it's the shared weak point, not something any single
architecture solved.

---

## The three approaches

### 1. Vector RAG (`implementation/`)

**Methodology.** The baseline. `ingest.py` splits every knowledge-base
document into fixed 500-character chunks (200-character overlap), embeds each
with `text-embedding-3-large`, and stores them in a Chroma collection
(`vector_db/`). `answer.py` does one plain similarity search
(`retriever.invoke(question, k=10)`) — no query rewriting, no re-ranking —
and hands the 10 nearest chunks straight to `gpt-4.1-nano` for a single
completion call.

**Pros**
- Simplest possible pipeline: one embedding call, one chat completion, done.
- Fastest by a wide margin (1.40s average) and cheapest per question.
- Works well whenever the answer lives in one chunk that's semantically close
  to the question as literally phrased.

**Cons**
- No query understanding — an ambiguous or oddly-phrased question can miss
  the right chunk entirely, with no mechanism to notice or recover.
- No cross-document reasoning: it can't combine facts from two different
  source files, which is exactly what relationship/spanning/holistic
  questions require.
- Weakest of the three on every single category except numerical (tied).

**Cost.** Never instrumented this session (no per-call logging was built for
this backend), so there's no measured dollar figure. Architecturally: one
`text-embedding-3-large` call (negligible cost) plus one `gpt-4.1-nano`
completion over roughly 2,000–3,000 tokens of context. Given nano's per-token
pricing, this should land somewhere in the fraction-of-a-cent range — the
cheapest of the three by construction (fewest calls, cheapest per-token
model) — but "not measured" should be read as exactly that, not as "free."

### 2. Pro RAG / agentic (`pro_implementation/`)

**Methodology.** A more careful single-shot pipeline. `ingest.py` sends each
of the 76 source documents to an LLM (`gpt-4.1-nano`) that splits it into
overlapping chunks with a generated headline, summary, and the original text
— richer than Vector RAG's blind character-count split — producing 510
chunks in a separate Chroma collection (`preprocessed_db/`). At answer time:

1. **Rewrite** the question into a sharper search query (1 LLM call).
2. **Fetch twice** — once for the original question, once for the rewritten
   one — 20 candidates each (embedding calls only, no LLM).
3. **Merge** the two candidate sets, deduped (no LLM call).
4. **Rerank** all merged candidates by relevance with an LLM call, then take
   the top 10.
5. **Answer** with those 10 chunks (1 LLM call).

Total: 3 chat-completion calls and 2 embedding calls per question. It was
originally configured for `groq/openai/gpt-oss-120b`; no `GROQ_API_KEY` is
configured in this project, so it ran on `openai/gpt-4.1-nano` instead —
**what's measured here is the rewrite/dual-fetch/rerank architecture on the
same model tier as Vector RAG**, not a test of a bigger underlying model.

**Pros**
- Query rewriting recovers from ambiguous phrasing; dual-fetch catches
  paraphrase mismatches a single query would miss.
- LLM reranking measurably fixes ordering mistakes plain vector similarity
  makes — this is the single best backend on direct_fact (4.84) precisely
  because reranking reliably surfaces the one sharpest chunk.
- Beats Vector RAG on every category, sometimes by a wide margin
  (comparative 3.80→4.30, relationship 4.00→4.50).

**Cons**
- ~3x the LLM calls of Vector RAG, and it shows: 4.25s average latency
  (~3x Vector RAG's).
- Still a single-shot design underneath the extra steps — it has no way to
  recognize "I don't actually have enough" and go looking further. Reranking
  10 already-retrieved chunks can't fix a question that needs a 32nd chunk
  nobody fetched. Its holistic score (3.50) is barely better than Vector
  RAG's (3.40) for exactly this reason.

**Cost.** Also not instrumented. Architecturally, expect roughly 3–4x Vector
RAG's per-question cost (3 chat completions instead of 1, plus double the
embedding calls), on the same nano-tier pricing — likely still sub-cent per
question, but not the "free" that an untracked "n/a" might suggest next to
Vector RAG's.

### 3. Orchestrator — RAG + Wiki fallback (`orchestrator/`, built this session)

**Methodology.** The one architecture that adapts its own cost per question:

1. **Expand** the query into 2–3 alternate phrasings (`gpt-5-mini`, minimal
   reasoning effort).
2. **Retrieve** for the original question and every variant from the same
   `vector_db/` Vector RAG uses, then **round-robin merge** the results
   (interleaving across queries rather than concatenating) so no single
   query's results crowd out the others, deduped to a final 10 chunks.
3. **Attempt + self-assess** in one call (`gpt-5-mini`, minimal reasoning):
   draft an answer *and* report whether the given context was actually
   enough, and if not, what's missing. Field order matters here — the model
   states what's missing before writing the answer, so it isn't rationalizing
   sufficiency after already committing to prose.
4. **If sufficient** → return that answer. This is the cheap path.
5. **If not** → hand the existing iterative wiki agent (`gpt-5-mini`, medium
   reasoning; plan → fetch → critique, up to 3 rounds) a hint-augmented
   version of the question (original question + what's missing), merge its
   retrieved wiki pages with the original RAG chunks, and compose the final
   answer (`gpt-5-mini`, medium reasoning) using the *original, unmodified*
   question — the hint is never shown to the step that writes the
   user-facing answer.

**Pros**
- Best overall accuracy of the three (4.64/5), and the clear winner on
  comparative, relationship, and spanning — the categories multi-hop
  reasoning actually matters for.
- Adaptive by design: 89% of questions (133/150) resolve on the cheap path
  alone; only 11% (17/150) pay for the expensive wiki escalation.
- Fully instrumented — every question logs which path it took, per-stage
  latency, and per-stage token cost, so the mechanism is auditable rather
  than a black box.
- Demonstrated solving a genuine multi-hop case end-to-end during
  development ("who is the technical lead for the product that costs
  $X/month" — a fact requiring a contract lookup *and* an unrelated
  employee record) that neither other backend has a structural way to reach.

**Cons**
- Highest latency by a wide margin: 8.60s average, driven by the 11% that
  escalate (33.48s average latency on just those).
- The self-assessed sufficiency gate is a **known, only partially mitigated
  risk** — it was directly observed reporting "sufficient" on a question
  where it had actually miscalculated a total ($3,504,000 vs. the correct
  $3,510,000), silently skipping the wiki fallback that might have caught
  it. The accuracy gains are real in aggregate, but the gate can be wrong
  with confidence on individual questions.
- Still doesn't solve holistic questions (3.90/5) — the best of the three,
  but still the weakest category for every backend tested. Aggregation
  across many documents remains an open problem this architecture reduces
  but doesn't close.
- The most complex of the three to maintain: it calls into two other
  backends' internals (`implementation.answer`'s retriever,
  `wiki_implementation.answer_iterative`'s whole loop) rather than being
  self-contained.

**Cost.** The only backend with real, measured numbers, and they tell the
real story:

| Path | Share of questions | Accuracy | Avg. latency | Avg. cost |
|---|---|---|---|---|
| RAG only | 89% (133/150) | 4.66/5 | 5.42s | $0.000479 |
| RAG + wiki fallback | 11% (17/150) | 4.47/5 | 33.48s | $0.007782 |
| **Blended average** | 150/150 | 4.64/5 | 8.60s | **$0.001307** |

The wiki fallback costs roughly **16x** more per question than the cheap
path — but because it only fires on 1 in 9 questions, the blended average
stays close to the cheap end. This is the concrete payoff of the RAG-first
design: it captures most of the wiki agent's accuracy benefit while paying
its cost rarely, not on every question.

---

## What worked well

- **Root-cause fixes had outsized impact.** A one-line title-resolution bug
  and a single empty wiki page were each worth fixing directly — cheap,
  verifiable, and higher-leverage than any amount of prompt tuning aimed at
  the same symptom.
- **Routing hints beat richer per-entity summaries.** Adding a short
  "for this kind of question, check this page" section to the wiki's index
  measurably helped aggregate-question routing; making every entity's index
  line more fact-dense was tried, measured, and reverted — it cost more in
  index bloat than it gained.
- **Model capability was the biggest lever in the whole project.** Swapping
  the wiki agent's model (`gpt-4.1-nano` → `gpt-5-mini` with reasoning)
  moved the needle further than any retrieval or prompt change attempted
  before it — confirming that for genuinely hard multi-hop questions, the
  bottleneck was reasoning depth, not retrieval cleverness.
- **The orchestrator's cost/accuracy tradeoff is real, not assumed.** It
  isn't just "the average of the other two" — it beats both on overall
  accuracy while keeping blended cost close to the cheap end, because the
  routing decision (89/11) actually works most of the time.

## What could be improved

- **Holistic/aggregation questions are still unsolved.** Every architecture
  tops out under 4.0 here. The deterministic metrics pages built earlier
  this session (`Contract Metrics`, `Compensation & Recognition` — computed
  in plain Python from extracted facts, not LLM arithmetic) are the right
  direction, but no backend's retrieval step reliably finds them yet.
- **Cost instrumentation is inconsistent.** Only the Orchestrator has
  call-level cost logging. A rigorous 3-way cost comparison needs the same
  instrumentation added to Vector RAG and Pro RAG rather than the
  architectural estimates given here.
- **The sufficiency gate needs a harder look.** It works well in aggregate
  but has a demonstrated failure mode (confidently wrong, not escalating).
  A verification step, a stricter prompt, or accepting the tradeoff
  explicitly are all reasonable next moves — right now it's an open risk.
- **Pro RAG was evaluated on a substituted model.** Its designed model
  (`groq/openai/gpt-oss-120b`) was never actually tested due to a missing
  API key; what's measured is the agentic *pattern* on a smaller model, not
  the architecture's full potential.
- **Sequential escalation vs. parallel merge is still unexplored.** The
  Orchestrator escalates to wiki only after RAG reports insufficiency. A
  design where both run concurrently and results are merged regardless was
  raised earlier as a "later" idea and remains untried.
