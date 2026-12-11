"""Renders the whole vault as a force-directed node-link graph in one
self-contained HTML file and opens it in a browser - the "here is the wiki" view,
meant to be screenshotted. wiki_app.py's graph_svg() only draws the pages a single
question touched; this draws every page and every [[link]] between them.

Run from the repo root as a module, not a file path:

    uv run python -m wiki_implementation.graph_view

Same as the rest of this package: the absolute `wiki_implementation.` import only
resolves when the repo root is on sys.path, and `python path/to/graph_view.py` puts
this directory there instead.

Layout is d3-force from a CDN rather than a hand-rolled simulation, and the graph
data is inlined into the HTML so the page needs no local server (file:// + fetch
would hit CORS).

Color: the dataviz reference palette's dark categorical slots (blue/yellow/magenta/
green), validated all-pairs against the dark surface. Two constraints shaped it:

- Five page types could not be colored safely - no five-hue subset of that palette
  clears the all-pairs CVD floors, and a node graph is an all-pairs form (any node
  can end up beside any other). So `company` and `synthesis` fold into one
  "overview" group; they're the non-entity, cross-cutting pages either way.
- green (overview) vs yellow (customers) still lands in the 6-8 CVD warn band, which
  is only legal with secondary encoding. Type is therefore carried by size and
  labels too, never hue alone: overview pages render large and always labeled,
  customers render as small unlabeled dots.
"""

import json
import webbrowser
from collections import Counter
from pathlib import Path

from wiki_implementation.graph_data import parse_vault

OUT = Path(__file__).parent / "graph_view.html"

# company + synthesis folded together - see module docstring
TYPE_GROUP = {
    "employee": "employees",
    "customer": "customers",
    "product": "products",
    "company": "overview",
    "synthesis": "overview",
}

GROUP_COLOR = {
    "employees": "#3987e5",
    "customers": "#c98500",
    "products": "#d55181",
    "overview": "#008300",
}

SURFACE = "#141413"


def build_graph() -> dict:
    """parse_vault() plus what the layout needs: a folded `group` and a `degree` per
    node. Degree is computed here rather than in JS because d3.forceLink rewrites
    link.source/target into node objects, so counting them client-side means
    counting before or after that mutation and getting it wrong one of those times."""
    vault = parse_vault()
    degree = Counter()
    for link in vault["links"]:
        degree[link["source"]] += 1
        degree[link["target"]] += 1

    nodes = [
        {
            "id": node["id"],
            "group": TYPE_GROUP[node["type"]],
            "degree": degree[node["id"]],
        }
        for node in vault["nodes"]
    ]
    return {"nodes": nodes, "links": vault["links"]}


HTML = """<!doctype html>
<meta charset="utf-8">
<title>Insurellm wiki - link graph</title>
<script src="https://cdn.jsdelivr.net/npm/d3@7/dist/d3.min.js"></script>
<style>
  body {{
    margin: 0; background: {surface};
    color: #fff; font: 14px system-ui, -apple-system, "Segoe UI", sans-serif;
  }}
  header {{ padding: 22px 28px 0; }}
  h1 {{ margin: 0; font-size: 19px; font-weight: 600; }}
  .sub {{ margin-top: 5px; color: #c3c2b7; font-size: 13px; }}
  .legend {{ display: flex; gap: 20px; margin: 14px 0 0; }}
  .legend div {{ display: flex; align-items: center; gap: 7px; color: #c3c2b7; }}
  .swatch {{ width: 11px; height: 11px; border-radius: 50%; }}
  text {{ pointer-events: none; font-size: 10px; fill: #c3c2b7; }}
  text.hub {{ font-size: 12px; fill: #fff; font-weight: 600; }}
  circle {{ stroke: {surface}; stroke-width: 2; cursor: grab; }}
</style>
<header>
  <h1>Insurellm wiki - {n_nodes} pages, {n_links} links</h1>
  <div class="sub">Every page generated from the 76 raw documents, connected by its
    [[wikilinks]]. Node size = number of links. Drag to rearrange.</div>
  <div class="legend">{legend}</div>
</header>
<svg id="graph"></svg>
<script>
const data = {data};
const width = window.innerWidth, height = window.innerHeight - 150;
const color = {colors};

// overview pages are the hubs - a fixed large radius, so they read as a distinct
// class by size as well as hue (see the CVD note in graph_view.py's docstring).
data.nodes.forEach(d => {{
  d.r = d.group === "overview" ? 15 : 4 + Math.sqrt(d.degree) * 1.7;
  d.label = d.group === "overview" || d.group === "products";
}});

const svg = d3.select("#graph").attr("width", width).attr("height", height);
const view = svg.append("g");   // everything lives here so fit() can transform it
const link = view.append("g").attr("stroke", "#fff").attr("stroke-opacity", 0.13)
  .selectAll("line").data(data.links).join("line");
const node = view.append("g").selectAll("circle").data(data.nodes).join("circle")
  .attr("r", d => d.r).attr("fill", d => color[d.group]);
const label = view.append("g").selectAll("text")
  .data(data.nodes.filter(d => d.label)).join("text")
  .attr("class", d => d.group === "overview" ? "hub" : null)
  .attr("text-anchor", "middle").text(d => d.id);

node.append("title").text(d => `${{d.id}} - ${{d.group}}, ${{d.degree}} links`);

function draw() {{
  link.attr("x1", d => d.source.x).attr("y1", d => d.source.y)
      .attr("x2", d => d.target.x).attr("y2", d => d.target.y);
  node.attr("cx", d => d.x).attr("cy", d => d.y);
  label.attr("x", d => d.x).attr("y", d => d.y - d.r - 4);
}}

// The settled layout's own extent has nothing to do with the window's, so frame it
// with a viewBox - otherwise the graph sits in a small clump in the middle with dead
// space all around, which is useless for a screenshot. A viewBox rather than a
// transform on `view`: preserveAspectRatio does the centering and scaling itself, so
// there's no scale factor to compute and get wrong.
function fit() {{
  const pad = 40;
  const xs = data.nodes.map(d => d.x), ys = data.nodes.map(d => d.y);
  const [x0, x1] = [Math.min(...xs) - pad, Math.max(...xs) + pad];
  const [y0, y1] = [Math.min(...ys) - pad, Math.max(...ys) + pad];
  svg.attr("viewBox", [x0, y0, x1 - x0, y1 - y0].join(" "));
}}

const sim = d3.forceSimulation(data.nodes)
  .force("link", d3.forceLink(data.links).id(d => d.id).distance(80).strength(0.3))
  .force("charge", d3.forceManyBody().strength(-420))
  // forceX/forceY instead of forceCenter, with y pulled harder than x: that biases the
  // layout toward the frame's wide aspect. forceCenter alone settles into a roughly
  // square clump, and viewBox fitting a square into a 16:9 frame can only add side
  // margins - the spread has to come from the layout, not the scaling.
  .force("x", d3.forceX(width / 2).strength(0.03))
  .force("y", d3.forceY(height / 2).strength(0.10))
  // hubs get extra clearance: they're the only labeled nodes, and their labels are
  // what collides when they settle close together
  .force("collide", d3.forceCollide(d => d.r + (d.group === "overview" ? 34 : 5)))
  .on("tick", draw);

// Settle synchronously, then draw and fit once: the page opens on a finished layout
// instead of an animation, and nothing about the screenshot depends on when the
// simulation happens to reach alphaMin.
sim.stop();
for (let i = 0; i < 400; i++) sim.tick();
draw();
fit();

node.call(d3.drag()
  .on("start", (e, d) => {{ sim.alphaTarget(0.25).restart(); d.fx = d.x; d.fy = d.y; }})
  .on("drag", (e, d) => {{ d.fx = e.x; d.fy = e.y; }})
  .on("end", (e, d) => {{ sim.alphaTarget(0); d.fx = null; d.fy = null; }}));
</script>
"""


def render(open_browser: bool = True) -> Path:
    graph = build_graph()
    legend = "".join(
        f'<div><span class="swatch" style="background:{color}"></span>{group}</div>'
        for group, color in GROUP_COLOR.items()
    )
    OUT.write_text(
        HTML.format(
            surface=SURFACE,
            n_nodes=len(graph["nodes"]),
            n_links=len(graph["links"]),
            legend=legend,
            data=json.dumps(graph),
            colors=json.dumps(GROUP_COLOR),
        ),
        encoding="utf-8",
    )
    if open_browser:
        webbrowser.open(OUT.resolve().as_uri())
    return OUT


if __name__ == "__main__":
    graph = build_graph()
    print(f"{len(graph['nodes'])} nodes, {len(graph['links'])} links -> {render()}")
