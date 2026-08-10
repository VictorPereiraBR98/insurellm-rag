from pathlib import Path

import gradio as gr
import pandas as pd
from collections import Counter, defaultdict
from dotenv import load_dotenv

from evaluation.compare_report import (
    category_comparison_chart,
    category_comparison_dataframe,
    load_log,
    render_report_html,
    summarize,
    summarize_by_category,
    summarize_by_path,
)
from evaluation.eval import evaluate_all_retrieval, evaluate_all_answers
from evaluation.logger import LOG_DIR, new_log_path
from evaluation.test import load_tests
from implementation.answer import answer_question as rag_answer_question
from implementation.answer import fetch_context as rag_fetch_context
from orchestrator import answer as orchestrator_backend
from pro_implementation.answer import answer_question as pro_rag_answer_question
from pro_implementation.answer import fetch_context as pro_rag_fetch_context
from wiki_implementation import answer as wiki_backend
from wiki_implementation import answer_iterative as wiki_iterative_backend
from wiki_implementation.answer import answer_question as wiki_answer_question
from wiki_implementation.answer import fetch_context as wiki_fetch_context
from wiki_implementation.answer_iterative import answer_question as wiki_iterative_answer_question
from wiki_implementation.answer_iterative import fetch_context as wiki_iterative_fetch_context

load_dotenv(override=True)

BACKENDS = {
    "Vector RAG": (rag_fetch_context, rag_answer_question),
    "Pro RAG (agentic)": (pro_rag_fetch_context, pro_rag_answer_question),
    "Wiki Agent": (wiki_fetch_context, wiki_answer_question),
    "Wiki Agent (iterative)": (wiki_iterative_fetch_context, wiki_iterative_answer_question),
    "Orchestrator (RAG + Wiki fallback)": (orchestrator_backend.fetch_context, orchestrator_backend.answer_question),
}

_CATEGORY_COUNTS = Counter(t.category for t in load_tests())
CATEGORIES = sorted(_CATEGORY_COUNTS)
CATEGORY_CHOICES = [(f"{cat} ({_CATEGORY_COUNTS[cat]})", cat) for cat in CATEGORIES]


def _wiki_extra() -> dict:
    """Cheap, already-computed instrumentation for the last wiki-agent question:
    which pages the model picked (its closest thing to a reasoning trace) and the
    token usage of both calls it made. No extra LLM call."""
    if not wiki_backend.last_calls:
        return {}
    usage = [
        {"prompt_tokens": c.usage.prompt_tokens, "completion_tokens": c.usage.completion_tokens}
        for c in wiki_backend.last_calls
    ]
    return {"wiki_selected_pages": list(wiki_backend.last_selection), "token_usage": usage}


def _wiki_iterative_extra() -> dict:
    """Same idea as _wiki_extra, but for the iterative backend: the per-round trace
    (requested/resolved/failed titles, critique verdicts) instead of a single selection,
    plus token usage across however many calls that question actually took."""
    if not wiki_iterative_backend.last_calls:
        return {}
    usage = [
        {"prompt_tokens": c.usage.prompt_tokens, "completion_tokens": c.usage.completion_tokens}
        for c in wiki_iterative_backend.last_calls
    ]
    return {"wiki_rounds": list(wiki_iterative_backend.last_rounds), "token_usage": usage}


def _orchestrator_extra() -> dict:
    """Which path this question took (rag_only vs rag_then_wiki), per-stage timing,
    and token usage across every call made this question (RAG stages plus, if it
    escalated, the wiki agent's own calls - orchestrator.answer_question() already
    folds those into its own last_calls)."""
    if not orchestrator_backend.last_calls:
        return {}
    usage = [
        {"prompt_tokens": c.usage.prompt_tokens, "completion_tokens": c.usage.completion_tokens}
        for c in orchestrator_backend.last_calls
    ]
    return {
        "path_taken": orchestrator_backend.last_path,
        "stage_seconds": dict(orchestrator_backend.last_stage_seconds),
        "token_usage": usage,
    }


# Per-backend hook for cheap extra logging fields; backends without one just log the
# common fields (question/answer/scores/retrieval) that evaluate_all_answers always logs.
EXTRA_LOG_FNS = {
    "Wiki Agent": _wiki_extra,
    "Wiki Agent (iterative)": _wiki_iterative_extra,
    "Orchestrator (RAG + Wiki fallback)": _orchestrator_extra,
}

# Color coding thresholds - Retrieval
MRR_GREEN = 0.9
MRR_AMBER = 0.75
NDCG_GREEN = 0.9
NDCG_AMBER = 0.75
COVERAGE_GREEN = 90.0
COVERAGE_AMBER = 75.0

# Color coding thresholds - Answer (1-5 scale)
ANSWER_GREEN = 4.5
ANSWER_AMBER = 4.0


def get_color(value: float, metric_type: str) -> str:
    """Get color based on metric value and type."""
    if metric_type == "mrr":
        if value >= MRR_GREEN:
            return "green"
        elif value >= MRR_AMBER:
            return "orange"
        else:
            return "red"
    elif metric_type == "ndcg":
        if value >= NDCG_GREEN:
            return "green"
        elif value >= NDCG_AMBER:
            return "orange"
        else:
            return "red"
    elif metric_type == "coverage":
        if value >= COVERAGE_GREEN:
            return "green"
        elif value >= COVERAGE_AMBER:
            return "orange"
        else:
            return "red"
    elif metric_type in ["accuracy", "completeness", "relevance"]:
        if value >= ANSWER_GREEN:
            return "green"
        elif value >= ANSWER_AMBER:
            return "orange"
        else:
            return "red"
    return "black"


def format_metric_html(
    label: str,
    value: float,
    metric_type: str,
    is_percentage: bool = False,
    score_format: bool = False,
) -> str:
    """Format a metric with color coding."""
    color = get_color(value, metric_type)
    if is_percentage:
        value_str = f"{value:.1f}%"
    elif score_format:
        value_str = f"{value:.2f}/5"
    else:
        value_str = f"{value:.4f}"
    return f"""
    <div style="margin: 10px 0; padding: 15px; background-color: #f5f5f5; border-radius: 8px; border-left: 5px solid {color};">
        <div style="font-size: 14px; color: #666; margin-bottom: 5px;">{label}</div>
        <div style="font-size: 28px; font-weight: bold; color: {color};">{value_str}</div>
    </div>
    """


def format_run_status_html(passed: int, total: int, errors: list[str]) -> str:
    """Green banner when every test scored, plus an amber block per distinct failure."""
    if not errors:
        return f"""
        <div style="margin-top: 20px; padding: 10px; background-color: #d4edda; border-radius: 5px; text-align: center; border: 1px solid #c3e6cb;">
            <span style="font-size: 14px; color: #155724; font-weight: bold;">✓ Evaluation Complete: {total} tests</span>
        </div>
        """
    by_type = Counter(error.split(":")[0] for error in errors)
    breakdown = "".join(f"<li>{count} × {name}</li>" for name, count in by_type.most_common())
    return f"""
    <div style="margin-top: 20px; padding: 10px; background-color: #fff3cd; border-radius: 5px; border: 1px solid #ffeeba;">
        <div style="font-size: 14px; color: #856404; font-weight: bold;">
            ⚠ Partial results: {passed} of {total} tests scored, {len(errors)} failed
        </div>
        <ul style="font-size: 12px; color: #856404; margin: 6px 0 6px 18px;">{breakdown}</ul>
        <div style="font-size: 12px; color: #856404;">
            Averages below cover the {passed} tests that scored. Full messages are in the terminal.
        </div>
    </div>
    """


def no_results_html(total: int, errors: list[str]) -> str:
    """Every test failed, so there is nothing to average."""
    return f"""
    <div style="padding: 15px; background-color: #f8d7da; border-radius: 5px; border: 1px solid #f5c6cb;">
        <div style="font-size: 14px; color: #721c24; font-weight: bold;">
            ✗ No tests scored — all {total} failed
        </div>
        <div style="font-size: 12px; color: #721c24; margin-top: 6px;">
            First error: {errors[0] if errors else "no tests found"}
        </div>
    </div>
    """


def log_line_html(path) -> str:
    return f'<div style="font-size: 11px; color: #999; margin-top: 8px;">📝 Per-question log: {path}</div>'


def run_retrieval_evaluation(backend, categories=None, progress=gr.Progress()):
    """Run retrieval evaluation and yield updates."""
    total_mrr = 0.0
    total_ndcg = 0.0
    total_coverage = 0.0
    category_mrr = defaultdict(list)
    count = 0
    attempted = 0
    errors = []

    fetch_context_fn, _ = BACKENDS[backend]
    log_path = new_log_path(backend, "retrieval")
    for test, result, prog_value, error in evaluate_all_retrieval(
        fetch_context_fn, categories=set(categories) if categories else None, log_path=log_path
    ):
        attempted += 1
        progress(prog_value, desc=f"Evaluating test {attempted}...")

        if error:
            errors.append(error)
            continue

        count += 1
        total_mrr += result.mrr
        total_ndcg += result.ndcg
        total_coverage += result.keyword_coverage

        category_mrr[test.category].append(result.mrr)

    if count == 0:
        return no_results_html(attempted, errors), pd.DataFrame(
            columns=["Category", "Average MRR"]
        )

    # Calculate final averages over the tests that actually scored
    avg_mrr = total_mrr / count
    avg_ndcg = total_ndcg / count
    avg_coverage = total_coverage / count

    # Create final summary metrics HTML
    final_html = f"""
    <div style="padding: 0;">
        {format_metric_html("Mean Reciprocal Rank (MRR)", avg_mrr, "mrr")}
        {format_metric_html("Normalized DCG (nDCG)", avg_ndcg, "ndcg")}
        {format_metric_html("Keyword Coverage", avg_coverage, "coverage", is_percentage=True)}
        {format_run_status_html(count, attempted, errors)}
        {log_line_html(log_path)}
    </div>
    """

    # Create final bar chart data
    category_data = []
    for category, mrr_scores in category_mrr.items():
        avg_cat_mrr = sum(mrr_scores) / len(mrr_scores)
        category_data.append({"Category": category, "Average MRR": avg_cat_mrr})

    df = pd.DataFrame(category_data, columns=["Category", "Average MRR"])

    return final_html, df


def run_answer_evaluation(backend, categories=None, progress=gr.Progress()):
    """Run answer evaluation and yield updates (async)."""
    total_accuracy = 0.0
    total_completeness = 0.0
    total_relevance = 0.0
    category_accuracy = defaultdict(list)
    count = 0
    attempted = 0
    errors = []

    _, answer_question_fn = BACKENDS[backend]
    log_path = new_log_path(backend, "answers")
    for test, result, prog_value, error in evaluate_all_answers(
        answer_question_fn,
        categories=set(categories) if categories else None,
        log_path=log_path,
        extra_fn=EXTRA_LOG_FNS.get(backend),
    ):
        attempted += 1
        progress(prog_value, desc=f"Evaluating test {attempted}...")

        if error:
            errors.append(error)
            continue

        count += 1
        total_accuracy += result.accuracy
        total_completeness += result.completeness
        total_relevance += result.relevance

        category_accuracy[test.category].append(result.accuracy)

    if count == 0:
        return no_results_html(attempted, errors), pd.DataFrame(
            columns=["Category", "Average Accuracy"]
        )

    # Calculate final averages over the tests that actually scored
    avg_accuracy = total_accuracy / count
    avg_completeness = total_completeness / count
    avg_relevance = total_relevance / count

    # Create final summary metrics HTML
    final_html = f"""
    <div style="padding: 0;">
        {format_metric_html("Accuracy", avg_accuracy, "accuracy", score_format=True)}
        {format_metric_html("Completeness", avg_completeness, "completeness", score_format=True)}
        {format_metric_html("Relevance", avg_relevance, "relevance", score_format=True)}
        {format_run_status_html(count, attempted, errors)}
        {log_line_html(log_path)}
    </div>
    """

    # Create final bar chart data
    category_data = []
    for category, accuracy_scores in category_accuracy.items():
        avg_cat_accuracy = sum(accuracy_scores) / len(accuracy_scores)
        category_data.append({"Category": category, "Average Accuracy": avg_cat_accuracy})

    df = pd.DataFrame(category_data, columns=["Category", "Average Accuracy"])

    return final_html, df


def _list_log_files() -> list[tuple[str, str]]:
    """(label, value) pairs for the comparison dropdowns - newest first. label is
    the filename (already carries timestamp + backend name); value is the full
    path evaluation.compare_report.load_log needs."""
    files = sorted(Path(LOG_DIR).glob("*_answers.jsonl"), key=lambda p: p.name, reverse=True)
    return [(f.name, str(f)) for f in files]


def generate_comparison_report(baseline_path: str, orchestrator_path: str):
    if not baseline_path or not orchestrator_path:
        empty_df = pd.DataFrame(columns=["Category", "Backend", "Accuracy"])
        return (
            "<p style='opacity:0.6;'>Pick a baseline log and an orchestrator log, then click Generate.</p>",
            category_comparison_chart(empty_df),
        )

    baseline_name = Path(baseline_path).stem
    orchestrator_name = Path(orchestrator_path).stem
    baseline_records = load_log(baseline_path)
    orchestrator_records = load_log(orchestrator_path)

    html = render_report_html(
        baseline_name,
        summarize(baseline_records),
        orchestrator_name,
        summarize(orchestrator_records),
        path_split=summarize_by_path(orchestrator_records) or None,
        category_split=(summarize_by_category(baseline_records), summarize_by_category(orchestrator_records)),
    )
    category_df = category_comparison_dataframe(baseline_name, baseline_records, orchestrator_name, orchestrator_records)
    chart = category_comparison_chart(category_df)

    return html, chart


def main():
    """Launch the Gradio evaluation app."""
    theme = gr.themes.Soft(font=["Inter", "system-ui", "sans-serif"])

    with gr.Blocks(title="RAG Evaluation Dashboard") as app:
        gr.Markdown("# 📊 RAG Evaluation Dashboard")
        gr.Markdown("Evaluate retrieval and answer quality for the Insurellm RAG system")

        backend_selector = gr.Dropdown(
            choices=list(BACKENDS.keys()),
            value="Vector RAG",
            label="Backend",
        )
        category_selector = gr.CheckboxGroup(
            choices=CATEGORY_CHOICES,
            value=CATEGORIES,
            label="Categories to include (uncheck the strong ones to iterate faster on the weak ones)",
        )

        # RETRIEVAL SECTION
        gr.Markdown("## 🔍 Retrieval Evaluation")

        retrieval_button = gr.Button("Run Evaluation", variant="primary", size="lg")

        with gr.Row():
            with gr.Column(scale=1):
                retrieval_metrics = gr.HTML(
                    "<div style='padding: 20px; text-align: center; color: #999;'>Click 'Run Evaluation' to start</div>"
                )

            with gr.Column(scale=1):
                retrieval_chart = gr.BarPlot(
                    x="Category",
                    y="Average MRR",
                    title="Average MRR by Category",
                    y_lim=[0, 1],
                    height=400,
                )

        # ANSWERING SECTION
        gr.Markdown("## 💬 Answer Evaluation")

        answer_button = gr.Button("Run Evaluation", variant="primary", size="lg")

        with gr.Row():
            with gr.Column(scale=1):
                answer_metrics = gr.HTML(
                    "<div style='padding: 20px; text-align: center; color: #999;'>Click 'Run Evaluation' to start</div>"
                )

            with gr.Column(scale=1):
                answer_chart = gr.BarPlot(
                    x="Category",
                    y="Average Accuracy",
                    title="Average Accuracy by Category",
                    y_lim=[1, 5],
                    height=400,
                )

        # COMPARISON REPORT SECTION
        gr.Markdown("## 📈 Comparison Report")
        gr.Markdown(
            "Pick two logs from `evaluation/logs/` (e.g. a Vector RAG run and an "
            "Orchestrator run over the same categories) to compare accuracy, "
            "latency, and cost side by side."
        )

        with gr.Row():
            baseline_log_selector = gr.Dropdown(choices=_list_log_files(), label="Baseline log")
            orchestrator_log_selector = gr.Dropdown(choices=_list_log_files(), label="Orchestrator log")
            refresh_logs_button = gr.Button("🔄 Refresh log list", size="sm")

        generate_report_button = gr.Button("Generate Report", variant="primary", size="lg")

        with gr.Row():
            with gr.Column(scale=1):
                report_output = gr.HTML(
                    "<p style='opacity:0.6;'>Pick a baseline log and an orchestrator log, then click Generate.</p>"
                )

            with gr.Column(scale=1):
                # gr.BarPlot's color= only stacks bars - it has no grouped/clustered
                # mode - so this is a hand-built Altair chart (gr.Plot) instead,
                # using xOffset for genuine side-by-side bars per category.
                comparison_chart = gr.Plot(label="Answer Accuracy by Category - Baseline vs Orchestrator")

        # Wire up the evaluations
        retrieval_button.click(
            fn=run_retrieval_evaluation,
            inputs=[backend_selector, category_selector],
            outputs=[retrieval_metrics, retrieval_chart],
        )

        answer_button.click(
            fn=run_answer_evaluation,
            inputs=[backend_selector, category_selector],
            outputs=[answer_metrics, answer_chart],
        )

        refresh_logs_button.click(
            fn=lambda: (gr.Dropdown(choices=_list_log_files()), gr.Dropdown(choices=_list_log_files())),
            outputs=[baseline_log_selector, orchestrator_log_selector],
        )

        generate_report_button.click(
            fn=generate_comparison_report,
            inputs=[baseline_log_selector, orchestrator_log_selector],
            outputs=[report_output, comparison_chart],
        )

    app.launch(inbrowser=True, theme=theme)


if __name__ == "__main__":
    main()
