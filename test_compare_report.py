"""Self-check for evaluation/compare_report.py's pure aggregation logic. No API
calls, no files, synthetic record dicts only."""

from evaluation.compare_report import (
    _record_cost,
    category_comparison_chart,
    category_comparison_dataframe,
    render_report_html,
    short_label,
    summarize,
    summarize_by_category,
    summarize_by_path,
    unique_labels,
)

RECORD_WITH_USAGE = {
    "accuracy": 4.0,
    "completeness": 5.0,
    "relevance": 5.0,
    "latency_seconds": 2.0,
    "token_usage": [{"prompt_tokens": 1000, "completion_tokens": 100}],
}

RECORD_WITHOUT_USAGE = {
    "accuracy": 3.0,
    "completeness": 3.0,
    "relevance": 3.0,
    "latency_seconds": 1.0,
    # no token_usage key at all - e.g. a backend with no extra_fn logging cost
}


def test_record_cost_known_model():
    cost = _record_cost(RECORD_WITH_USAGE)
    assert cost is not None and cost > 0


def test_record_cost_missing_usage_is_none_not_zero():
    assert _record_cost(RECORD_WITHOUT_USAGE) is None


def test_summarize_excludes_missing_cost_from_average_instead_of_treating_as_zero():
    summary = summarize([RECORD_WITH_USAGE, RECORD_WITHOUT_USAGE])
    assert summary["count"] == 2
    assert summary["accuracy"] == 3.5
    assert summary["cost_known_for"] == 1
    # if missing cost were treated as 0, the mean would be roughly halved - it must
    # instead equal RECORD_WITH_USAGE's own cost, since it's the only one counted.
    assert summary["cost"] == _record_cost(RECORD_WITH_USAGE)


def test_summarize_empty_list_returns_none_not_a_crash():
    summary = summarize([])
    assert summary["count"] == 0
    assert summary["accuracy"] is None
    assert summary["cost"] is None


def test_summarize_by_path_groups_and_counts_percentages():
    records = [
        {**RECORD_WITH_USAGE, "path_taken": "rag_only"},
        {**RECORD_WITH_USAGE, "path_taken": "rag_only"},
        {**RECORD_WITHOUT_USAGE, "path_taken": "rag_then_wiki"},
    ]
    grouped = summarize_by_path(records)
    assert set(grouped) == {"rag_only", "rag_then_wiki"}
    assert grouped["rag_only"]["count"] == 2
    assert grouped["rag_only"]["percentage"] == 100.0 * 2 / 3
    assert grouped["rag_then_wiki"]["count"] == 1


def test_summarize_by_path_ignores_records_without_path_taken():
    records = [RECORD_WITHOUT_USAGE, {**RECORD_WITH_USAGE, "path_taken": "rag_only"}]
    grouped = summarize_by_path(records)
    assert set(grouped) == {"rag_only"}
    assert grouped["rag_only"]["count"] == 1


def test_summarize_by_category_groups_by_category_field():
    records = [
        {**RECORD_WITH_USAGE, "category": "relationship"},
        {**RECORD_WITHOUT_USAGE, "category": "relationship"},
        {**RECORD_WITH_USAGE, "category": "holistic"},
    ]
    grouped = summarize_by_category(records)
    assert set(grouped) == {"relationship", "holistic"}
    assert grouped["relationship"]["count"] == 2
    assert grouped["relationship"]["accuracy"] == 3.5
    assert grouped["holistic"]["accuracy"] == 4.0


def test_short_label_strips_timestamp_and_answers_suffix():
    assert short_label("evaluation/logs/20260807-091447_pro_rag_(agentic)_answers.jsonl") == "pro rag (agentic)"


def test_unique_labels_disambiguates_two_runs_of_the_same_backend():
    labels = unique_labels(
        [
            "logs/20260807-090744_vector_rag_answers.jsonl",
            "logs/20260807-131827_vector_rag_answers.jsonl",
            "logs/20260807-092852_orchestrator_answers.jsonl",
        ]
    )
    # identical labels would merge two runs into one chart series / table column
    assert len(set(labels)) == 3
    assert labels[2] == "orchestrator"


def test_category_comparison_dataframe_has_one_row_per_backend_per_category():
    baseline_records = [{**RECORD_WITH_USAGE, "category": "relationship"}]
    orchestrator_records = [
        {**RECORD_WITHOUT_USAGE, "category": "relationship"},
        {**RECORD_WITH_USAGE, "category": "holistic"},
    ]
    df = category_comparison_dataframe([("Baseline", baseline_records), ("Orchestrator", orchestrator_records)])

    assert list(df.columns) == ["Category", "Backend", "Accuracy"]
    assert len(df) == 3  # relationship x2 backends + holistic x1 backend (baseline has no holistic data)
    relationship_rows = df[df["Category"] == "relationship"]
    assert set(relationship_rows["Backend"]) == {"Baseline", "Orchestrator"}
    baseline_relationship = relationship_rows[relationship_rows["Backend"] == "Baseline"]["Accuracy"].iloc[0]
    assert baseline_relationship == 4.0


def test_category_comparison_dataframe_handles_three_backends():
    """The reason this module was generalized - two logs at a time couldn't show the
    three-way comparison the benchmark is actually about."""
    records = [{**RECORD_WITH_USAGE, "category": "holistic"}]
    df = category_comparison_dataframe([("Vector", records), ("Pro", records), ("Orchestrator", records)])
    assert len(df) == 3
    assert set(df["Backend"]) == {"Vector", "Pro", "Orchestrator"}


def test_category_comparison_dataframe_empty_when_no_records():
    df = category_comparison_dataframe([("Baseline", []), ("Orchestrator", [])])
    assert list(df.columns) == ["Category", "Backend", "Accuracy"]
    assert df.empty


def test_render_report_html_has_a_column_per_backend():
    records = [{**RECORD_WITH_USAGE, "category": "holistic", "path_taken": "rag_only"}]
    html = render_report_html([("Vector", records), ("Pro", records), ("Orchestrator", records)])
    assert html.count("<th>Vector</th>") == 2  # metric table + per-category table
    for name in ("Pro", "Orchestrator"):
        assert f"<th>{name}</th>" in html
    assert "accuracy by path taken" in html  # path split rendered for logs that have one


def test_category_comparison_chart_uses_grouped_not_stacked_encoding():
    """gr.BarPlot's color= only stacks - the whole point of building this chart by
    hand is genuine side-by-side bars, which in Vega-Lite means an xOffset
    encoding keyed by Backend, sharing one Category x-axis (not one bar segment
    stacked per backend, and not a separate x-axis per backend)."""
    df = category_comparison_dataframe(
        [
            ("Baseline", [{**RECORD_WITH_USAGE, "category": "relationship"}]),
            ("Orchestrator", [{**RECORD_WITHOUT_USAGE, "category": "relationship"}]),
        ]
    )
    spec = category_comparison_chart(df).to_dict()

    assert spec["encoding"]["x"]["field"] == "Category"
    assert spec["encoding"]["xOffset"]["field"] == "Backend"
    assert spec["encoding"]["y"]["field"] == "Accuracy"
    assert spec["mark"]["type"] == "bar"


def test_category_comparison_chart_clips_bars_to_the_non_zero_y_domain():
    """Bars are drawn from 0 while the y domain starts at 1 - without clip, they run
    through the axis and over the category labels."""
    df = category_comparison_dataframe([("Baseline", [{**RECORD_WITH_USAGE, "category": "relationship"}])])
    spec = category_comparison_chart(df).to_dict()
    assert spec["mark"]["clip"] is True
    assert spec["encoding"]["y"]["scale"]["domain"] == [1, 5]


def test_category_comparison_chart_keeps_backends_in_selection_order():
    records = [{**RECORD_WITH_USAGE, "category": "holistic"}]
    df = category_comparison_dataframe([("Vector", records), ("Pro", records), ("Orchestrator", records)])
    spec = category_comparison_chart(df).to_dict()
    # not alphabetical - matches the report table's column order
    assert spec["encoding"]["color"]["sort"] == ["Vector", "Pro", "Orchestrator"]


if __name__ == "__main__":
    test_record_cost_known_model()
    test_record_cost_missing_usage_is_none_not_zero()
    test_summarize_excludes_missing_cost_from_average_instead_of_treating_as_zero()
    test_summarize_empty_list_returns_none_not_a_crash()
    test_summarize_by_path_groups_and_counts_percentages()
    test_summarize_by_path_ignores_records_without_path_taken()
    test_summarize_by_category_groups_by_category_field()
    test_short_label_strips_timestamp_and_answers_suffix()
    test_unique_labels_disambiguates_two_runs_of_the_same_backend()
    test_category_comparison_dataframe_has_one_row_per_backend_per_category()
    test_category_comparison_dataframe_handles_three_backends()
    test_category_comparison_dataframe_empty_when_no_records()
    test_render_report_html_has_a_column_per_backend()
    test_category_comparison_chart_uses_grouped_not_stacked_encoding()
    test_category_comparison_chart_clips_bars_to_the_non_zero_y_domain()
    test_category_comparison_chart_keeps_backends_in_selection_order()
    print("OK")
