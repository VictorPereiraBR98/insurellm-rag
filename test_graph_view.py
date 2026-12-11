"""Self-check for wiki_implementation/graph_view.py. Reads wiki-vault/ only - no
API calls, no browser."""

from wiki_implementation.graph_view import GROUP_COLOR, TYPE_GROUP, build_graph, render


def test_every_page_type_folds_to_a_colored_group():
    graph = build_graph()
    groups = {node["group"] for node in graph["nodes"]}
    assert groups <= set(GROUP_COLOR), f"ungrouped: {groups - set(GROUP_COLOR)}"
    # company + synthesis share one group - five types can't be colored all-pairs safely
    assert TYPE_GROUP["company"] == TYPE_GROUP["synthesis"] == "overview"


def test_degree_counts_both_ends_of_every_link():
    graph = build_graph()
    by_id = {node["id"]: node for node in graph["nodes"]}
    assert sum(n["degree"] for n in graph["nodes"]) == 2 * len(graph["links"])
    # a wiki with no links at all would silently render as scattered dots
    assert max(n["degree"] for n in graph["nodes"]) > 0
    for link in graph["links"]:
        assert link["source"] in by_id and link["target"] in by_id


def test_render_inlines_the_data_so_the_page_needs_no_server():
    html = render(open_browser=False).read_text(encoding="utf-8")
    assert '"nodes"' in html and '"links"' in html
    assert "fetch(" not in html


if __name__ == "__main__":
    test_every_page_type_folds_to_a_colored_group()
    test_degree_counts_both_ends_of_every_link()
    test_render_inlines_the_data_so_the_page_needs_no_server()
    print("OK")
