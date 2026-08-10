"""
Turns two evaluation JSONL logs (see evaluation/logger.py) into a side-by-side
comparison: accuracy/completeness/relevance, latency, and cost. Orchestrator-style
logs (with a "path_taken" field) also get broken down by path, so you can see
whether the cheap RAG-only path stays accurate or is quietly getting things wrong
while confidently skipping the wiki fallback.

Pure functions only - no Gradio, no file I/O beyond reading the log itself - so
this is unit-testable on synthetic records (see test_compare_report.py) and
reusable from a notebook or script if a CLI is ever wanted later. evaluator.py's
Comparison Report tab is the only current caller of render_report_html().

Every backend logs latency_seconds (evaluation/eval.py instruments this
generically). Not every backend logs token_usage - "Vector RAG" has no extra_fn
today, so cost is unknown for it, not zero. Cost is computed assuming every
logged call used gpt-5-mini, which is true for every backend that logs
token_usage today (wiki, wiki-iterative, orchestrator); this is a simplification,
not a per-call model lookup, and would need revisiting if a backend later logs
calls to a different model.
"""

import json
from pathlib import Path

import altair as alt
import litellm
import pandas as pd

ASSUMED_MODEL = "gpt-5-mini"


def load_log(path: str | Path) -> list[dict]:
    records = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def _mean(values: list[float]) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _record_cost(record: dict) -> float | None:
    """Total cost across every call logged for this question, or None if this
    record has no token usage logged at all (e.g. a backend with no extra_fn) or
    ASSUMED_MODEL isn't in litellm's pricing table."""
    usage = record.get("token_usage")
    if not usage:
        return None
    pricing = litellm.model_cost.get(ASSUMED_MODEL)
    if not pricing:
        return None
    total = 0.0
    for call in usage:
        total += call["prompt_tokens"] * pricing["input_cost_per_token"]
        total += call["completion_tokens"] * pricing["output_cost_per_token"]
    return total


def summarize(records: list[dict]) -> dict:
    """Mean accuracy/completeness/relevance/latency/cost over `records`. Cost and
    latency are averaged only over records that actually have that data - a
    backend with no cost logging doesn't get penalized to 0."""
    costs = [_record_cost(r) for r in records]
    return {
        "count": len(records),
        "accuracy": _mean([r.get("accuracy") for r in records]),
        "completeness": _mean([r.get("completeness") for r in records]),
        "relevance": _mean([r.get("relevance") for r in records]),
        "latency_seconds": _mean([r.get("latency_seconds") for r in records]),
        "cost": _mean(costs),
        "cost_known_for": sum(1 for c in costs if c is not None),
    }


def summarize_by_path(records: list[dict]) -> dict[str, dict]:
    """Group by `path_taken` (only present in orchestrator-style logs) and
    summarize each group, plus a count/percentage of the total."""
    groups: dict[str, list[dict]] = {}
    for r in records:
        path = r.get("path_taken")
        if path:
            groups.setdefault(path, []).append(r)

    total = sum(len(g) for g in groups.values())
    result = {}
    for path, group_records in groups.items():
        entry = summarize(group_records)
        entry["percentage"] = 100.0 * len(group_records) / total if total else 0.0
        result[path] = entry
    return result


def summarize_by_category(records: list[dict]) -> dict[str, dict]:
    """Group by `category` (present on every record, unlike path_taken) and
    summarize each group - the per-category accuracy breakdown every other
    single-backend chart in this dashboard already shows, now for two backends."""
    groups: dict[str, list[dict]] = {}
    for r in records:
        category = r.get("category")
        if category:
            groups.setdefault(category, []).append(r)
    return {category: summarize(group_records) for category, group_records in groups.items()}


def category_comparison_dataframe(
    baseline_name: str, baseline_records: list[dict], orchestrator_name: str, orchestrator_records: list[dict]
) -> pd.DataFrame:
    """Long-format (Category, Backend, Accuracy) rows, one pair per category - the
    input category_comparison_chart() needs to draw two bars per category."""
    baseline_by_category = summarize_by_category(baseline_records)
    orchestrator_by_category = summarize_by_category(orchestrator_records)
    categories = sorted(set(baseline_by_category) | set(orchestrator_by_category))

    rows = []
    for category in categories:
        for name, by_category in ((baseline_name, baseline_by_category), (orchestrator_name, orchestrator_by_category)):
            accuracy = by_category.get(category, {}).get("accuracy")
            if accuracy is not None:
                rows.append({"Category": category, "Backend": name, "Accuracy": accuracy})
    return pd.DataFrame(rows, columns=["Category", "Backend", "Accuracy"])


def category_comparison_chart(df: pd.DataFrame) -> alt.Chart:
    """True side-by-side grouped bars, two per category - one for each backend.
    gr.BarPlot's `color=` parameter only stacks bars, it has no grouped/clustered
    mode in this Gradio version; Altair's `xOffset` encoding (sharing one
    category axis, offsetting bars within each category by Backend) is what
    actually produces the grouped layout, so the chart is built directly with
    Altair and shown via gr.Plot instead of gr.BarPlot."""
    return (
        alt.Chart(df)
        .mark_bar()
        .encode(
            x=alt.X("Category:N", title="Category"),
            xOffset=alt.XOffset("Backend:N"),
            y=alt.Y("Accuracy:Q", title="Accuracy", scale=alt.Scale(domain=[1, 5])),
            color=alt.Color("Backend:N", title="Backend"),
            tooltip=["Category", "Backend", "Accuracy"],
        )
        .properties(title="Answer Accuracy by Category", width=460, height=380)
    )


def _fmt(value: float | None, suffix: str = "", digits: int = 2) -> str:
    return f"{value:.{digits}f}{suffix}" if value is not None else "n/a"


def render_report_html(
    baseline_name: str,
    baseline_summary: dict,
    orchestrator_name: str,
    orchestrator_summary: dict,
    path_split: dict | None = None,
    category_split: tuple[dict, dict] | None = None,
) -> str:
    def metric_row(label, key, suffix="", digits=2):
        b = _fmt(baseline_summary.get(key), suffix, digits)
        o = _fmt(orchestrator_summary.get(key), suffix, digits)
        return f"<tr><td>{label}</td><td>{b}</td><td>{o}</td></tr>"

    rows = "".join(
        [
            metric_row("Accuracy", "accuracy", "/5"),
            metric_row("Completeness", "completeness", "/5"),
            metric_row("Relevance", "relevance", "/5"),
            metric_row("Avg latency", "latency_seconds", "s"),
            metric_row("Avg cost", "cost", "", 6),
        ]
    )

    html = f"""
    <div style="font-size:12px; opacity:0.7; margin-bottom:10px;">
        Caveat: {orchestrator_name} changes more than one thing vs. {baseline_name}
        (query expansion, model, and conditional wiki fallback all at once) - this
        compares the two systems as they are, not a controlled ablation of any one change.
    </div>
    <table style="width:100%; border-collapse:collapse; margin-bottom:16px;">
        <tr style="opacity:0.6; text-align:left;"><th>Metric</th><th>{baseline_name}</th><th>{orchestrator_name}</th></tr>
        {rows}
    </table>
    """

    if path_split:
        path_rows = "".join(
            f"<tr><td>{path}</td><td>{s['count']} ({s['percentage']:.0f}%)</td>"
            f"<td>{_fmt(s['accuracy'], '/5')}</td><td>{_fmt(s['latency_seconds'], 's')}</td>"
            f"<td>{_fmt(s['cost'], '', 6)}</td></tr>"
            for path, s in sorted(path_split.items())
        )
        html += f"""
        <h4 style="margin:0 0 6px;">{orchestrator_name} - accuracy by path taken</h4>
        <div style="font-size:12px; opacity:0.7; margin-bottom:6px;">
            If "rag_only" accuracy is much lower than "rag_then_wiki", the
            sufficiency gate is confidently answering questions it shouldn't.
        </div>
        <table style="width:100%; border-collapse:collapse;">
            <tr style="opacity:0.6; text-align:left;"><th>Path</th><th>Count</th><th>Accuracy</th><th>Latency</th><th>Cost</th></tr>
            {path_rows}
        </table>
        """

    if category_split:
        baseline_by_category, orchestrator_by_category = category_split
        categories = sorted(set(baseline_by_category) | set(orchestrator_by_category))
        category_rows = "".join(
            f"<tr><td>{category}</td>"
            f"<td>{_fmt(baseline_by_category.get(category, {}).get('accuracy'), '/5')}</td>"
            f"<td>{_fmt(orchestrator_by_category.get(category, {}).get('accuracy'), '/5')}</td></tr>"
            for category in categories
        )
        html += f"""
        <h4 style="margin:16px 0 6px;">Accuracy by category</h4>
        <table style="width:100%; border-collapse:collapse;">
            <tr style="opacity:0.6; text-align:left;"><th>Category</th><th>{baseline_name}</th><th>{orchestrator_name}</th></tr>
            {category_rows}
        </table>
        """

    return html
