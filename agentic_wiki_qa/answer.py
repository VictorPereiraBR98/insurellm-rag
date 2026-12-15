"""Low-overhead wiki QA using the OpenAI Agents SDK and bounded file tools."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agents import Agent, ModelSettings, Runner, add_trace_processor, function_tool, trace
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from agentic_wiki_qa.prompts import (
    CHECKER_INSTRUCTIONS,
    CHECKER_REVIEW_INSTRUCTIONS,
    EXPANSION_INSTRUCTIONS,
    FINAL_CHECKER_INSTRUCTIONS,
    REPAIR_INSTRUCTIONS,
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
ENTITY_MAX_ROUNDS = 3
RECOVERY_PAGE_LIMIT = 5
RECOVERY_SEARCH_TERM_LIMIT = 8
RECOVERY_SEARCH_HIT_LIMIT = 12


class DraftAnswer(BaseModel):
    answer: str = Field(description="Concise answer grounded in the pages read, with page citations.")
    needs_more: bool = Field(
        description="True when any important requested fact remains unsupported or is explicitly reported unavailable."
    )
    missing_facts: list[str] = Field(default_factory=list)
    cited_pages: list[str] = Field(default_factory=list)


class CompletenessVerdict(BaseModel):
    complete: bool
    missing_facts: list[str] = Field(default_factory=list)
    reason: str = Field(description="One concise sentence explaining the decision.")
    recovery_needed: bool = Field(
        default=False,
        description="True when newly discovered wiki pages should be passed to the answer agent for one repair pass.",
    )
    recovery_pages: list[str] = Field(
        default_factory=list,
        description="Exact wiki-relative paths of newly read pages containing evidence needed for repair.",
    )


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


def _page_catalog(exclude: set[str] | None = None) -> str:
    rows = []
    exclude = exclude or set()
    for folder in ("synthesis", "company", "products", "employees", "customers"):
        paths = sorted((WIKI_ROOT / folder).glob("*.md"), key=lambda p: p.name.casefold())
        rows.extend(
            f"- {folder}/{path.name}"
            for path in paths
            if (Path(folder) / path.name).as_posix() not in exclude
        )
    return "\n".join(rows)


def _search_wiki(terms: list[str], excluded_pages: set[str]) -> list[dict[str, Any]]:
    """Find literal keyword matches in unread Markdown pages, preferring ripgrep."""
    normalized_terms = []
    seen_terms = set()
    for term in terms:
        value = str(term).replace("\r", " ").replace("\n", " ").strip()[:80]
        if value and value.casefold() not in seen_terms:
            normalized_terms.append(value)
            seen_terms.add(value.casefold())
        if len(normalized_terms) >= RECOVERY_SEARCH_TERM_LIMIT:
            break
    if not normalized_terms:
        return []

    rg_path = shutil.which("rg")
    if rg_path:
        command = [
            rg_path,
            "--json",
            "--ignore-case",
            "--fixed-strings",
            "--glob",
            "*.md",
            "--max-count",
            "2",
        ]
        for term in normalized_terms:
            command.extend(["--regexp", term])
        command.append(".")
        try:
            result = subprocess.run(
                command,
                cwd=WIKI_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
                check=False,
            )
            if result.returncode in (0, 1):
                hits = []
                for line in result.stdout.splitlines():
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if event.get("type") != "match":
                        continue
                    data = event.get("data", {})
                    raw_path = data.get("path", {}).get("text", "")
                    path = Path(raw_path).as_posix()
                    if path.startswith("wiki-vault/"):
                        path = path.removeprefix("wiki-vault/")
                    if not path or path in excluded_pages:
                        continue
                    hits.append(
                        {
                            "path": path,
                            "line": int(data.get("line_number", 0) or 0),
                            "text": data.get("lines", {}).get("text", "").strip()[:500],
                            "engine": "ripgrep",
                        }
                    )
                    if len(hits) >= RECOVERY_SEARCH_HIT_LIMIT:
                        return hits
                return hits
        except (OSError, subprocess.TimeoutExpired):
            pass

    # Portable fallback for machines without ripgrep or where its invocation fails.
    hits = []
    lowered_terms = [term.casefold() for term in normalized_terms]
    for page in sorted(WIKI_ROOT.rglob("*.md"), key=lambda path: path.as_posix().casefold()):
        relative = page.relative_to(WIKI_ROOT).as_posix()
        if relative in excluded_pages:
            continue
        try:
            lines = page.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            continue
        count = 0
        for line_number, line in enumerate(lines, start=1):
            folded = line.casefold()
            if any(term in folded for term in lowered_terms):
                hits.append(
                    {
                        "path": relative,
                        "line": line_number,
                        "text": line.strip()[:500],
                        "engine": "python_fallback",
                    }
                )
                count += 1
                if count >= 2 or len(hits) >= RECOVERY_SEARCH_HIT_LIMIT:
                    break
        if len(hits) >= RECOVERY_SEARCH_HIT_LIMIT:
            break
    return hits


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


def _claims_unavailable(answer: str) -> bool:
    """Catch explicit not-found answers even if the model fails to set needs_more."""
    text = answer.casefold()
    markers = (
        "not stated",
        "does not state",
        "do not state",
        "not specified",
        "not available",
        "not found",
        "don't know",
        "do not know",
        "not sure",
        "no information",
        "not provided",
        "doesn't mention",
        "does not mention",
        "doesn't contain",
        "does not contain",
        "could not find",
        "couldn't find",
        "cannot find",
        "cannot confirm",
        "cannot determine",
        "unable to establish",
        "unable to verify",
        "cannot establish",
        "does not establish",
        "doesn't establish",
        "does not confirm",
        "doesn't confirm",
        "couldn't fully verify",
        "could not fully verify",
        "not established",
        "unavailable",
    )
    return any(marker in text for marker in markers)


def answer_question(question: str) -> AgentAnswer:
    """Answer one question; all response paths pass through the completeness checker."""
    pages_read: dict[str, str] = {}
    usage_totals = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    expanded = False
    answer_repaired = False
    trace_id = ""
    checker_decisions: list[dict[str, Any]] = []
    recovery_page_paths: list[str] = []
    recovery_searches: list[dict[str, Any]] = []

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
    @function_tool
    def search_wiki(terms: list[str]) -> str:
        """Search unread wiki Markdown for literal terms; return only paths and matching lines."""
        if recovery_searches:
            return "Keyword search has already run. Use its matches or the available page catalog."
        hits = _search_wiki(terms, set(pages_read))
        recovery_searches.append({"terms": terms[:RECOVERY_SEARCH_TERM_LIMIT], "hits": hits})
        if not hits:
            return "No keyword matches in unread wiki pages. Use the available page catalog to choose likely pages."
        return "\n".join(
            f"{hit['path']}:{hit['line']}: {hit['text']}" for hit in hits
        )

    @function_tool
    def read_recovery_pages(paths: list[str]) -> str:
        """Read up to five new exact wiki page paths selected during checker discovery."""
        output = []
        for requested in paths:
            if len(recovery_page_paths) >= RECOVERY_PAGE_LIMIT:
                output.append(
                    f"Recovery page limit reached ({RECOVERY_PAGE_LIMIT}); use the evidence already read."
                )
                break
            try:
                page_path, relative = _safe_page(
                    requested, {"synthesis", "company", "products", "employees", "customers"}
                )
            except ValueError as exc:
                output.append(f"Could not read {requested}: {exc}")
                continue
            if relative in pages_read:
                output.append(f"Already supplied as evidence: wiki-vault/{relative}")
                continue
            content = page_path.read_text(encoding="utf-8")
            pages_read[relative] = content
            recovery_page_paths.append(relative)
            output.append(f"[wiki-vault/{relative}]\n{content}")
        return "\n\n".join(output) if output else "No new pages were opened."

    checker = Agent(
        name="Completeness Checker",
        model=MODEL,
        model_settings=MODEL_SETTINGS,
        instructions=CHECKER_REVIEW_INSTRUCTIONS,
        output_type=CompletenessVerdict,
    )
    discovery_checker = Agent(
        name="Completeness Checker with Discovery",
        model=MODEL,
        model_settings=MODEL_SETTINGS,
        instructions=CHECKER_INSTRUCTIONS,
        tools=[search_wiki, read_recovery_pages],
        output_type=CompletenessVerdict,
    )
    final_checker = Agent(
        name="Final Completeness Checker",
        model=MODEL,
        model_settings=MODEL_SETTINGS,
        instructions=FINAL_CHECKER_INSTRUCTIONS,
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
            f"Draft needs_more: {draft.needs_more}\n"
            f"Draft missing facts: {draft.missing_facts}\n\n"
            f"Evidence and page references:\n{_evidence(pages_read)}\n\n"
            f"Available unread wiki pages:\n{_page_catalog(set(pages_read))}"
        )
        discovery_triggered = draft.needs_more or _claims_unavailable(draft.answer)
        active_checker = discovery_checker if discovery_triggered else checker
        checked = Runner.run_sync(active_checker, verdict_input, max_turns=10 if discovery_triggered else 2)
        add_usage(checked)
        verdict = checked.final_output
        if not isinstance(verdict, CompletenessVerdict):
            verdict = CompletenessVerdict.model_validate(verdict)
        checker_decisions.append(verdict.model_dump())

        # A no-tool review can still recognize an unavailable answer and request discovery.
        # Honor that structured signal by rerunning the checker with its wiki tools enabled.
        if verdict.recovery_needed and not discovery_triggered:
            discovery_triggered = True
            discovery_input = (
                f"{verdict_input}\n\n"
                f"The initial checker identified unresolved facts: {verdict.missing_facts}. "
                f"Reason: {verdict.reason}\nUse the discovery tools to search and inspect likely pages."
            )
            discovery_result = Runner.run_sync(discovery_checker, discovery_input, max_turns=10)
            add_usage(discovery_result)
            verdict = discovery_result.final_output
            if not isinstance(verdict, CompletenessVerdict):
                verdict = CompletenessVerdict.model_validate(verdict)
            checker_decisions.append(verdict.model_dump())

        selected_recovery_pages = [
            Path(path.replace("\\", "/")).as_posix().removeprefix("wiki-vault/")
            for path in verdict.recovery_pages
        ]
        selected_recovery_pages = [
            path for path in selected_recovery_pages if path in recovery_page_paths
        ]
        if verdict.recovery_needed and selected_recovery_pages:
            answer_repaired = True
            repair_agent = Agent(
                name="Wiki QA — Evidence Repair",
                model=MODEL,
                model_settings=MODEL_SETTINGS,
                instructions=REPAIR_INSTRUCTIONS,
                output_type=DraftAnswer,
            )
            repair_prompt = (
                f"Question:\n{question}\n\nPrior draft:\n{draft.answer}\n"
                f"Missing facts identified by checker: {verdict.missing_facts}\n"
                f"Checker note: {verdict.reason}\n\n"
                f"Wiki evidence, including newly discovered pages:\n{_evidence(pages_read)}"
            )
            repaired_result = Runner.run_sync(repair_agent, repair_prompt, max_turns=2)
            add_usage(repaired_result)
            repaired_draft = _output(repaired_result)

            final_check = Runner.run_sync(
                final_checker,
                f"Question:\n{question}\n\nDraft answer:\n{repaired_draft.answer}\n\n"
                f"Evidence and page references:\n{_evidence(pages_read)}",
                max_turns=2,
            )
            add_usage(final_check)
            final_verdict = final_check.final_output
            if not isinstance(final_verdict, CompletenessVerdict):
                final_verdict = CompletenessVerdict.model_validate(final_verdict)
            checker_decisions.append(final_verdict.model_dump())
            if final_verdict.complete:
                draft = repaired_draft
            else:
                missing = ", ".join(final_verdict.missing_facts) or final_verdict.reason
                draft = DraftAnswer(
                    answer=f"I couldn't fully verify the answer from the pages reviewed. Remaining gap: {missing}.",
                    needs_more=True,
                    missing_facts=final_verdict.missing_facts or [missing],
                )
        elif not verdict.complete:
            missing = ", ".join(verdict.missing_facts) or verdict.reason
            draft = DraftAnswer(
                answer=f"I couldn't fully verify the answer from the pages reviewed. Remaining gap: {missing}.",
                needs_more=True,
                missing_facts=verdict.missing_facts or [missing],
            )

    cited = sorted(set(draft.cited_pages) | {f"wiki-vault/{path}" for path in pages_read})
    metadata = {
        "model": MODEL,
        "trace_id": trace_id,
        "trace_file": str(TRACE_DIR / f"{trace_id}.json"),
        "expanded": expanded,
        "discovery_triggered": discovery_triggered,
        "recovery_used": bool(recovery_searches or recovery_page_paths),
        "answer_repaired": answer_repaired,
        "pages_read": [f"wiki-vault/{path}" for path in pages_read],
        "recovery_pages": [f"wiki-vault/{path}" for path in recovery_page_paths],
        "recovery_searches": recovery_searches,
        "checker_decisions": checker_decisions,
        "usage": usage_totals,
        "trace_directory": str(TRACE_DIR),
    }
    return AgentAnswer(answer=draft.answer, sources=cited, metadata=metadata)
