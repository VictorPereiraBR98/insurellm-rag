"""
Turns any number of evaluation JSONL logs (see evaluation/logger.py) into a
side-by-side comparison: accuracy/completeness/relevance, latency, and cost.
Orchestrator-style logs (with a "path_taken" field) also get broken down by path,
so you can see whether the cheap RAG-only path stays accurate or is quietly
getting things wrong while confidently skipping the wiki fallback.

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
import re
from pathlib import Path

import altair as alt
import litellm
import pandas as pd

ASSUMED_MODEL = "gpt-5-mini"


def short_label(path: str | Path) -> str:
    """Readable backend name from a log filename. The raw stem
    ("20260807-091447_pro_rag_(agentic)_answers") overflows chart legends and
    table headers - both were visibly truncated before this existed."""
    stem = Path(path).stem
    trimmed = re.sub(r"_answers$", "", re.sub(r"^\d{8}-\d{6}_", "", stem)).replace("_", " ")
    return trimmed or stem


def unique_labels(paths: list[str | Path]) -> list[str]:
    """short_label() per path, disambiguated by run time when two logs of the same
    backend are compared - identical labels would silently merge two runs into one
    chart series and one table column."""
    labels = [short_label(p) for p in paths]
    return [
        f"{label} ({Path(p).stem[9:15]})" if labels.count(label) > 1 else label
        for label, p in zip(labels, paths)
    ]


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


def category_comparison_dataframe(named_records: list[tuple[str, list[dict]]]) -> pd.DataFrame:
    """Long-format (Category, Backend, Accuracy) rows, one per backend per category
    - the input category_comparison_chart() needs to draw one bar per backend
    within each category group."""
    by_backend = [(name, summarize_by_category(records)) for name, records in named_records]
    categories = sorted(set().union(*(set(by_category) for _, by_category in by_backend)) if by_backend else set())

    rows = []
    for category in categories:
        for name, by_category in by_backend:
            accuracy = by_category.get(category, {}).get("accuracy")
            if accuracy is not None:
                rows.append({"Category": category, "Backend": name, "Accuracy": accuracy})
    return pd.DataFrame(rows, columns=["Category", "Backend", "Accuracy"])


def category_comparison_chart(df: pd.DataFrame) -> alt.Chart:
    """True side-by-side grouped bars, one per backend per category.
    gr.BarPlot's `color=` parameter only stacks bars, it has no grouped/clustered
    mode in this Gradio version; Altair's `xOffset` encoding (sharing one
    category axis, offsetting bars within each category by Backend) is what
    actually produces the grouped layout, so the chart is built directly with
    Altair and shown via gr.Plot instead of gr.BarPlot.

    Width scales with bar count (categories x backends) rather than being fixed:
    at a fixed 460px, three backends over seven categories crammed 21 bars into
    space sized for 14 and pushed the legend out of the container. The legend sits
    on top for the same reason - a right-hand legend competes for width with the
    plot, and backend names are long.

    `clip=True` is load-bearing, not decoration. The y domain starts at 1 (the
    lowest score the judge can give, so a 0-baseline wastes a fifth of the plot),
    but bar marks are still drawn from 0 - unclipped they run straight through the
    axis and over the category labels below it. Clipping trims each bar at the
    domain floor instead.

    Backend order in the legend and within each group follows the order the logs
    were selected in (df row order), so the bars read left-to-right in the same
    order as the report table's columns."""
    bars = max(df["Category"].nunique() * df["Backend"].nunique(), 1)
    backend_order = list(dict.fromkeys(df["Backend"]))
    return (
        alt.Chart(df)
        .mark_bar(clip=True)
        .encode(
            x=alt.X("Category:N", title=None, axis=alt.Axis(labelAngle=-30)),
            xOffset=alt.XOffset("Backend:N", sort=backend_order),
            y=alt.Y("Accuracy:Q", title="Accuracy (1-5)", scale=alt.Scale(domain=[1, 5])),
            color=alt.Color(
                "Backend:N", title=None, sort=backend_order, legend=alt.Legend(orient="top", columns=1)
            ),
            tooltip=["Category", "Backend", alt.Tooltip("Accuracy:Q", format=".2f")],
        )
        .properties(title="Answer Accuracy by Category", width=max(360, 26 * bars), height=320)
    )


def _fmt(value: float | None, suffix: str = "", digits: int = 2) -> str:
    return f"{value:.{digits}f}{suffix}" if value is not None else "n/a"


def render_report_html(named_records: list[tuple[str, list[dict]]]) -> str:
    """One table column per backend, for however many logs were selected. Takes
    records rather than pre-computed summaries so the caller doesn't have to thread
    three parallel lists (summaries, path splits, category splits) through; every
    aggregation below is a pure function of the records."""
    names = [name for name, _ in named_records]
    summaries = [summarize(records) for _, records in named_records]
    header = "".join(f"<th>{name}</th>" for name in names)

    def metric_row(label, key, suffix="", digits=2):
        cells = "".join(f"<td>{_fmt(s.get(key), suffix, digits)}</td>" for s in summaries)
        return f"<tr><td>{label}</td>{cells}</tr>"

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
        Caveat: these backends differ in more than one way at a time (chunking,
        query handling, model, and conditional wiki fallback) - this compares the
        systems as they are, not a controlled ablation of any single change.
    </div>
    <table style="width:100%; border-collapse:collapse; margin-bottom:16px;">
        <tr style="opacity:0.6; text-align:left;"><th>Metric</th>{header}</tr>
        {rows}
    </table>
    """

    for name, records in named_records:
        path_split = summarize_by_path(records)
        if not path_split:
            continue
        path_rows = "".join(
            f"<tr><td>{path}</td><td>{s['count']} ({s['percentage']:.0f}%)</td>"
            f"<td>{_fmt(s['accuracy'], '/5')}</td><td>{_fmt(s['latency_seconds'], 's')}</td>"
            f"<td>{_fmt(s['cost'], '', 6)}</td></tr>"
            for path, s in sorted(path_split.items())
        )
        html += f"""
        <h4 style="margin:0 0 6px;">{name} - accuracy by path taken</h4>
        <div style="font-size:12px; opacity:0.7; margin-bottom:6px;">
            If "rag_only" accuracy is much lower than "rag_then_wiki", the
            sufficiency gate is confidently answering questions it shouldn't.
        </div>
        <table style="width:100%; border-collapse:collapse; margin-bottom:16px;">
            <tr style="opacity:0.6; text-align:left;"><th>Path</th><th>Count</th><th>Accuracy</th><th>Latency</th><th>Cost</th></tr>
            {path_rows}
        </table>
        """

    by_category = [summarize_by_category(records) for _, records in named_records]
    categories = sorted(set().union(*(set(c) for c in by_category)) if by_category else set())
    if categories:
        category_rows = "".join(
            f"<tr><td>{category}</td>"
            + "".join(f"<td>{_fmt(c.get(category, {}).get('accuracy'), '/5')}</td>" for c in by_category)
            + "</tr>"
            for category in categories
        )
        html += f"""
        <h4 style="margin:16px 0 6px;">Accuracy by category</h4>
        <table style="width:100%; border-collapse:collapse;">
            <tr style="opacity:0.6; text-align:left;"><th>Category</th>{header}</tr>
            {category_rows}
        </table>
        """

    return html
