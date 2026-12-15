"""Low-overhead wiki QA using the OpenAI Agents SDK and bounded file tools."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agents import Agent, ModelSettings, Runner, add_trace_processor, function_tool, trace
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from agentic_wiki_qa.prompts import (
    CHECKER_INSTRUCTIONS,
    EXPANSION_INSTRUCTIONS,
    FALLBACK_INSTRUCTIONS,
    SYNTHESIS_INSTRUCTIONS,
)
from agentic_wiki_qa.trace_archive import JsonTraceArchive, TRACE_DIR

load_dotenv(override=True)
add_trace_processor(JsonTraceArchive())

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WIKI_ROOT = (PROJECT_ROOT / "wiki-vault").resolve()
MODEL = os.getenv("AGENTIC_WIKI_MODEL", "gpt-4.1-nano")
REASONING_EFFORT = os.getenv("AGENTIC_WIKI_REASONING_EFFORT", "low")
MODEL_SETTINGS = ModelSettings(reasoning={"effort": REASONING_EFFORT})
SYNTHESIS_ROUND_LIMIT = 2
SYNTHESIS_TOTAL_LIMIT = 4
SYNTHESIS_MAX_ROUNDS = 2
ENTITY_ROUND_LIMIT = 2
ENTITY_TOTAL_LIMIT = 3
ENTITY_MAX_ROUNDS = 2
FALLBACK_ROUND_LIMIT = 3
FALLBACK_TOTAL_LIMIT = 12
FALLBACK_MAX_ROUNDS = 4


class DraftAnswer(BaseModel):
    answer: str = Field(description="Concise answer grounded in the pages read, with page citations.")
    needs_more: bool = Field(description="True only when important requested facts remain unsupported.")
    missing_facts: list[str] = Field(default_factory=list)
    cited_pages: list[str] = Field(default_factory=list)


class CompletenessVerdict(BaseModel):
    complete: bool
    missing_facts: list[str] = Field(default_factory=list)
    reason: str = Field(description="One concise sentence explaining the decision.")


@dataclass
class AgentAnswer:
    answer: str
    sources: list[str]
    metadata: dict[str, Any] = field(default_factory=dict)


def _synthesis_catalog() -> str:
    notes_path = WIKI_ROOT / "routing_notes.md"
    if notes_path.is_file():
        notes = notes_path.read_text(encoding="utf-8")
        lines = [line.strip() for line in notes.splitlines() if line.strip().startswith("-")]
        if lines:
            catalog = []
            for line in lines:
                if line.startswith("- **[[") and "]]**" in line:
                    title_start = line.index("[[") + 2
                    title_end = line.index("]]**", title_start)
                    title = line[title_start:title_end]
                    description = line[title_end + 4 :].lstrip(" —–-")
                    catalog.append(f"- synthesis/{title}.md — {description}")
                else:
                    catalog.append(line)
            return "\n".join(catalog)
    return "\n".join(f"- {p.stem}" for p in sorted((WIKI_ROOT / "synthesis").glob("*.md")))


def _page_catalog() -> str:
    rows = []
    for folder in ("company", "products", "employees", "customers"):
        paths = sorted((WIKI_ROOT / folder).glob("*.md"), key=lambda p: p.name.casefold())
        rows.extend(f"- {folder}/{path.name}" for path in paths)
    return "\n".join(rows)


def _safe_page(relative_path: str, allowed_folders: set[str]) -> tuple[Path, str]:
    normalized = relative_path.replace("\\", "/").strip().removeprefix("wiki-vault/")
    if allowed_folders == {"synthesis"} and "/" not in normalized:
        if not Path(normalized).suffix:
            normalized += ".md"
        normalized = f"synthesis/{normalized}"
    candidate = (WIKI_ROOT / normalized).resolve()
    try:
        rel = candidate.relative_to(WIKI_ROOT)
    except ValueError as exc:
        raise ValueError("Page path must stay inside wiki-vault.") from exc
    if not rel.parts:
        raise ValueError("A wiki page path is required.")
    if rel.parts[0] not in allowed_folders or candidate.suffix.lower() != ".md":
        raise ValueError("Page is outside the folders available in this stage.")
    if not candidate.is_file():
        raise ValueError(f"Wiki page does not exist: {rel.as_posix()}")
    return candidate, rel.as_posix()


def _make_reader(
    allowed_folders: set[str],
    *,
    round_limit: int,
    total_limit: int,
    max_rounds: int,
    pages_read: dict[str, str],
    stage: str,
):
    stage_pages: set[str] = set()
    rounds_used = 0

    @function_tool
    def read_wiki_pages(paths: list[str]) -> str:
        """Read exact Markdown paths, within this stage's round and total budgets."""
        nonlocal rounds_used
        if rounds_used >= max_rounds:
            return f"Round limit reached for {stage}; use the evidence already read."
        rounds_used += 1
        output = []
        pages_this_round = 0
        for requested in paths:
            try:
                _, relative = _safe_page(requested, allowed_folders)
            except ValueError as exc:
                output.append(f"Could not read {requested}: {exc}")
                continue
            if relative in pages_read:
                output.append(f"Already read: wiki-vault/{relative}")
                continue
            if len(stage_pages) >= total_limit:
                output.append(f"Total page limit reached for {stage}; no more pages can be opened.")
                break
            if pages_this_round >= round_limit:
                output.append(
                    f"Round page limit reached for {stage}; you may use another round if one remains."
                )
                break
            content = (WIKI_ROOT / relative).read_text(encoding="utf-8")
            pages_read[relative] = content
            stage_pages.add(relative)
            pages_this_round += 1
            output.append(f"[wiki-vault/{relative}]\n{content}")
        return "\n\n".join(output) if output else "No pages were opened."

    return read_wiki_pages


def _evidence(pages_read: dict[str, str]) -> str:
    return "\n\n".join(f"[wiki-vault/{path}]\n{content}" for path, content in pages_read.items())


def _usage(result: Any) -> dict[str, int]:
    usage = result.context_wrapper.usage
    return {
        "requests": int(usage.requests),
        "input_tokens": int(usage.input_tokens),
        "output_tokens": int(usage.output_tokens),
        "total_tokens": int(usage.total_tokens),
    }


def _output(result: Any) -> DraftAnswer:
    value = result.final_output
    return value if isinstance(value, DraftAnswer) else DraftAnswer.model_validate(value)


def answer_question(question: str) -> AgentAnswer:
    """Answer one question; all response paths pass through the completeness checker."""
    pages_read: dict[str, str] = {}
    usage_totals = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    expanded = False
    used_fallback = False
    trace_id = ""
    checker_decisions: list[dict[str, Any]] = []

    def add_usage(result: Any) -> None:
        for key, value in _usage(result).items():
            usage_totals[key] += value

    synthesis_reader = _make_reader(
        {"synthesis"},
        round_limit=SYNTHESIS_ROUND_LIMIT,
        total_limit=SYNTHESIS_TOTAL_LIMIT,
        max_rounds=SYNTHESIS_MAX_ROUNDS,
        pages_read=pages_read,
        stage="synthesis",
    )
    synthesis_agent = Agent(
        name="Wiki QA — Synthesis",
        model=MODEL,
        model_settings=MODEL_SETTINGS,
        instructions=SYNTHESIS_INSTRUCTIONS.format(catalog=_synthesis_catalog()),
        tools=[synthesis_reader],
        output_type=DraftAnswer,
    )
    checker = Agent(
        name="Completeness Checker",
        model=MODEL,
        model_settings=MODEL_SETTINGS,
        instructions=CHECKER_INSTRUCTIONS,
        output_type=CompletenessVerdict,
    )

    with trace("Progressive disclosure wiki QA") as active_trace:
        trace_id = active_trace.trace_id
        first = Runner.run_sync(synthesis_agent, question, max_turns=8)
        add_usage(first)
        draft = _output(first)

        if draft.needs_more:
            expanded = True
            expansion_reader = _make_reader(
                {"company", "products", "employees", "customers"},
                round_limit=ENTITY_ROUND_LIMIT,
                total_limit=ENTITY_TOTAL_LIMIT,
                max_rounds=ENTITY_MAX_ROUNDS,
                pages_read=pages_read,
                stage="entity pages",
            )
            expansion_agent = Agent(
                name="Wiki QA — Additional Pages",
                model=MODEL,
                model_settings=MODEL_SETTINGS,
                instructions=EXPANSION_INSTRUCTIONS,
                tools=[expansion_reader],
                output_type=DraftAnswer,
            )
            prompt = (
                f"Question: {question}\n\nInitial draft: {draft.answer}\n"
                f"Missing facts: {draft.missing_facts}\n\nPages already read:\n{_evidence(pages_read)}"
                f"\n\nAvailable pages:\n{_page_catalog()}"
            )
            expanded_result = Runner.run_sync(expansion_agent, prompt, max_turns=8)
            add_usage(expanded_result)
            draft = _output(expanded_result)

        verdict_input = (
            f"Question:\n{question}\n\nDraft answer:\n{draft.answer}\n\n"
            f"Evidence and page references:\n{_evidence(pages_read)}"
        )
        checked = Runner.run_sync(checker, verdict_input, max_turns=2)
        add_usage(checked)
        verdict = checked.final_output
        if not isinstance(verdict, CompletenessVerdict):
            verdict = CompletenessVerdict.model_validate(verdict)
        checker_decisions.append(verdict.model_dump())

        if not verdict.complete:
            used_fallback = True
            fallback_reader = _make_reader(
                {"synthesis", "company", "products", "employees", "customers"},
                round_limit=FALLBACK_ROUND_LIMIT,
                total_limit=FALLBACK_TOTAL_LIMIT,
                max_rounds=FALLBACK_MAX_ROUNDS,
                pages_read=pages_read,
                stage="full wiki fallback",
            )
            fallback_agent = Agent(
                name="Full Wiki Agent",
                model=MODEL,
                model_settings=MODEL_SETTINGS,
                instructions=FALLBACK_INSTRUCTIONS,
                tools=[fallback_reader],
                output_type=DraftAnswer,
            )
            fallback_prompt = (
                f"Question: {question}\n\nPrior draft: {draft.answer}\n"
                f"Missing facts identified by checker: {verdict.missing_facts}\n"
                f"Checker note: {verdict.reason}\n\nPages already read:\n{_evidence(pages_read)}"
                f"\n\nSynthesis catalog:\n{_synthesis_catalog()}"
                f"\n\nAvailable pages:\n{_page_catalog()}"
            )
            fallback_result = Runner.run_sync(fallback_agent, fallback_prompt, max_turns=24)
            add_usage(fallback_result)
            fallback_draft = _output(fallback_result)

            final_check = Runner.run_sync(
                checker,
                f"Question:\n{question}\n\nDraft answer:\n{fallback_draft.answer}\n\n"
                f"Evidence and page references:\n{_evidence(pages_read)}",
                max_turns=2,
            )
            add_usage(final_check)
            final_verdict = final_check.final_output
            if not isinstance(final_verdict, CompletenessVerdict):
                final_verdict = CompletenessVerdict.model_validate(final_verdict)
            checker_decisions.append(final_verdict.model_dump())
            if final_verdict.complete:
                draft = fallback_draft
            else:
                missing = ", ".join(final_verdict.missing_facts) or final_verdict.reason
                draft = DraftAnswer(
                    answer=(
                        f"{fallback_draft.answer}\n\nI could not establish: {missing}."
                    ),
                    cited_pages=fallback_draft.cited_pages,
                )

    cited = sorted(set(draft.cited_pages) | {f"wiki-vault/{path}" for path in pages_read})
    metadata = {
        "model": MODEL,
        "trace_id": trace_id,
        "trace_file": str(TRACE_DIR / f"{trace_id}.json"),
        "expanded": expanded,
        "fallback_used": used_fallback,
        "pages_read": [f"wiki-vault/{path}" for path in pages_read],
        "checker_decisions": checker_decisions,
        "usage": usage_totals,
        "trace_directory": str(TRACE_DIR),
    }
    return AgentAnswer(answer=draft.answer, sources=cited, metadata=metadata)
