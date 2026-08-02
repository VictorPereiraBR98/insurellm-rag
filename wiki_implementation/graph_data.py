"""Parses wiki-vault/ into a {nodes, links} JSON graph for the Obsidian-style
graph view artifact. Rerun whenever the vault content changes."""

import json
import re
from pathlib import Path

WIKI = Path(__file__).parent.parent / "wiki-vault"
CATEGORY_DIRS = ["company", "products", "employees", "customers", "synthesis"]

FRONTMATTER_RE = re.compile(r'^---\ntitle:\s*"(.+?)"\ntype:\s*(\w+)', re.MULTILINE)
LINK_RE = re.compile(r"\[\[(.+?)\]\]")


def parse_vault():
    title_to_type = {}
    title_to_links = {}

    for category in CATEGORY_DIRS:
        for path in (WIKI / category).glob("*.md"):
            text = path.read_text(encoding="utf-8")
            match = FRONTMATTER_RE.search(text)
            title, ctype = match.group(1), match.group(2)
            title_to_type[title] = ctype
            title_to_links[title] = sorted(set(LINK_RE.findall(text)) - {title})

    nodes = [{"id": title, "type": ctype} for title, ctype in title_to_type.items()]
    links = [
        {"source": title, "target": target}
        for title, targets in title_to_links.items()
        for target in targets
        if target in title_to_type  # drop links to pages that don't exist yet
    ]
    return {"nodes": nodes, "links": links}


if __name__ == "__main__":
    data = parse_vault()
    out = Path(__file__).parent / "graph_data.json"
    out.write_text(json.dumps(data), encoding="utf-8")
    print(f"{len(data['nodes'])} nodes, {len(data['links'])} links -> {out}")
