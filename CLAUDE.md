# Delegation policy

Opus is the orchestrator. Think and synthesize yourself; delegate the reading
and the grinding to cheaper subagents via the Agent tool with an explicit
`model` parameter (subagents inherit Opus otherwise — always set it).

| Work | Model |
|---|---|
| Search, grep, "where is X", mapping files, reading many files | `haiku` |
| Code edits, tests, refactors, focused analysis of a known area | `sonnet` |
| Architecture, ambiguous requirements, synthesis, the final answer | opus (you, inline) |

Rules:

- Launch independent subagents in a single message so they run in parallel.
- Each subagent prompt is self-contained and states exactly what to return.
  Its report goes to you, not to the user.
- Never paste raw subagent output back. Process it, then answer.
- Skip delegation when the task is one file edit or a one-line answer —
  spawning an agent costs more than doing it.
