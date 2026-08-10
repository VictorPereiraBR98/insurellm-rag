"""Self-check for wiki_app's graph rendering. No API calls, reads wiki-vault/ only."""

from wiki_app import graph_svg, path_to_title, vault_graph


def test_graph_svg():
    types, adjacency = vault_graph()
    assert "Insurellm" in types, "vault hub page missing - has build_wiki.py run?"

    # A page with known links renders itself plus its neighbours, and nothing else.
    svg = graph_svg(["Insurellm"])
    assert "<svg" in svg and "<circle" in svg
    assert "1 pages opened" in svg
    neighbors = len(adjacency["Insurellm"])
    assert f"{min(neighbors, 24)} linked pages shown" in svg

    # Unknown titles are dropped, not crashed on.
    assert "No wiki pages resolved" in graph_svg(["Not A Real Page"])
    assert "1 pages opened" in graph_svg(["Insurellm", "Not A Real Page"])

    # rel_path -> title mapping is what chat() feeds graph_svg, so it must resolve.
    assert path_to_title()["company/Insurellm.md"] == "Insurellm"


if __name__ == "__main__":
    test_graph_svg()
    print("OK")
