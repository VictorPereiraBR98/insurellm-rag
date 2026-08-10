"""
Chat UI for the Wiki Agent backend (wiki_implementation/answer.py), with a
per-question instrumentation panel: pages retrieved, context size, token
cost, and an Obsidian-style view of the wiki subgraph that was used.

Sibling of app.py, which does the same for the Vector RAG backend.
"""

import math
from collections import Counter, defaultdict
from functools import lru_cache
from html import escape

import gradio as gr
from dotenv import load_dotenv
from litellm import completion_cost

from wiki_implementation import answer as wiki
from wiki_implementation.build_wiki import load_existing_records
from wiki_implementation.graph_data import parse_vault

load_dotenv(override=True)

ACCENT = "#ff7800"
TYPE_COLORS = {
    "company": "#ff7800",
    "product": "#4c9aff",
    "employee": "#36b37e",
    "customer": "#a06bff",
    "synthesis": "#e5b800",
}
MAX_NEIGHBORS = 24  # ponytail: hard cap so the outer ring stays readable; hidden count is shown


@lru_cache(maxsize=1)
def vault_graph():
    """(title -> type, title -> set of linked titles) for the whole vault, undirected."""
    graph = parse_vault()
    types = {node["id"]: node["type"] for node in graph["nodes"]}
    adjacency = defaultdict(set)
    for link in graph["links"]:
        adjacency[link["source"]].add(link["target"])
        adjacency[link["target"]].add(link["source"])
    return types, adjacency


@lru_cache(maxsize=1)
def path_to_title():
    """Retrieved docs carry rel_path in metadata; the graph is keyed by page title."""
    return {r.rel_path: r.title for r in load_existing_records()}


def as_text(content):
    """Gradio 6's Chatbot normalizes plain-string content into [{"type": "text", "text": ...}]."""
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content


def ring_position(index: int, count: int, radius: float) -> tuple[float, float]:
    """Place item `index` of `count` evenly on a circle centred at (300, 280)."""
    if count == 1:
        radius = 0.0
    angle = 2 * math.pi * index / count - math.pi / 2
    return 300 + radius * math.cos(angle), 280 + radius * math.sin(angle)


def graph_svg(used_titles: list[str]) -> str:
    """Inner ring = pages the agent opened, outer ring = pages they link to."""
    types, adjacency = vault_graph()
    used = [t for t in used_titles if t in types]
    if not used:
        return "<p style='color:#999;'>No wiki pages resolved for this question.</p>"

    neighbor_counts = Counter(n for t in used for n in adjacency[t] if n not in used)
    neighbors = [n for n, _ in neighbor_counts.most_common(MAX_NEIGHBORS)]
    hidden = len(neighbor_counts) - len(neighbors)

    position = {t: ring_position(i, len(used), 105) for i, t in enumerate(used)}
    position.update({t: ring_position(i, len(neighbors), 235) for i, t in enumerate(neighbors)})

    edges = "".join(
        f'<line x1="{position[a][0]:.1f}" y1="{position[a][1]:.1f}" '
        f'x2="{position[b][0]:.1f}" y2="{position[b][1]:.1f}" '
        f'stroke="currentColor" stroke-opacity="{0.45 if b in used else 0.15}" stroke-width="1"/>'
        for a in used
        for b in adjacency[a]
        if b in position and (b not in used or a < b)
    )

    def node_svg(title: str, is_used: bool) -> str:
        x, y = position[title]
        color = TYPE_COLORS.get(types[title], "#888")
        label = escape(title if len(title) <= 20 else title[:19] + "…")
        return (
            f"<g><title>{escape(title)}</title>"
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{9 if is_used else 5}" fill="{color}" '
            f'fill-opacity="{1 if is_used else 0.45}" stroke="currentColor" stroke-width="1"/>'
            f'<text x="{x:.1f}" y="{y + (22 if is_used else 16):.1f}" text-anchor="middle" '
            f'font-size="{11 if is_used else 9}" fill="currentColor" '
            f'fill-opacity="{0.95 if is_used else 0.5}">{label}</text></g>'
        )

    nodes = "".join(node_svg(t, False) for t in neighbors)
    nodes += "".join(node_svg(t, True) for t in used)
    legend = " · ".join(
        f'<span style="color:{c};">●</span> {name}' for name, c in TYPE_COLORS.items()
    )
    footer = f"{len(used)} pages opened, {len(neighbors)} linked pages shown"
    if hidden:
        footer += f", {hidden} hidden"

    return f"""
    <svg viewBox="0 0 600 570" style="width:100%; height:auto;">{edges}{nodes}</svg>
    <div style="font-size:11px; text-align:center; opacity:0.7;">{legend}</div>
    <div style="font-size:11px; text-align:center; opacity:0.7; margin-top:4px;">{footer}</div>
    """


def call_costs() -> str:
    """Tokens and USD for the two litellm calls the last question made."""
    rows = []
    total_cost = 0.0
    for label, response in zip(("page selection", "answer"), wiki.last_calls):
        usage = response.usage
        try:
            cost = completion_cost(response)
            total_cost += cost
            cost_str = f"${cost:.6f}"
        except Exception as exc:  # unknown model in litellm's price table
            cost_str = f"n/a ({type(exc).__name__})"
        rows.append(
            f"<tr><td>{label}</td><td>{usage.prompt_tokens:,}</td>"
            f"<td>{usage.completion_tokens:,}</td><td>{cost_str}</td></tr>"
        )
    return f"""
    <table style="width:100%; font-size:12px; border-collapse:collapse;">
      <tr style="opacity:0.6; text-align:left;"><th>call</th><th>in</th><th>out</th><th>cost</th></tr>
      {"".join(rows)}
      <tr style="font-weight:bold; border-top:1px solid currentColor;">
        <td>total</td><td></td><td></td><td>${total_cost:.6f}</td></tr>
    </table>
    """


def metrics_html(docs) -> str:
    context_chars = len("\n\n".join(doc.page_content for doc in docs))
    pages = "".join(
        f"<tr><td>{doc.metadata['source']}</td>"
        f"<td style='text-align:right;'>{len(doc.page_content):,}</td></tr>"
        for doc in docs
    )
    return f"""
    <h3 style="color:{ACCENT}; margin:0 0 6px;">Context</h3>
    <table style="width:100%; font-size:12px; border-collapse:collapse;">
      <tr style="opacity:0.6; text-align:left;"><th>page</th><th style="text-align:right;">chars</th></tr>
      {pages}
      <tr style="font-weight:bold; border-top:1px solid currentColor;">
        <td>{len(docs)} pages</td><td style="text-align:right;">{context_chars:,}</td></tr>
    </table>
    <h3 style="color:{ACCENT}; margin:14px 0 6px;">Cost</h3>
    {call_costs()}
    """


def chat(history):
    last_message = as_text(history[-1]["content"])
    prior = [{**m, "content": as_text(m["content"])} for m in history[:-1]]
    answer, docs = wiki.answer_question(last_message, prior)
    history.append({"role": "assistant", "content": answer})

    titles = [path_to_title().get(doc.metadata["source"], doc.metadata["source"]) for doc in docs]
    pages_markdown = "\n\n---\n\n".join(
        f"**{doc.metadata['source']}**\n\n{doc.page_content}" for doc in docs
    )
    return history, metrics_html(docs), graph_svg(titles), pages_markdown or "*nothing retrieved*"


def main():
    def put_message_in_chatbot(message, history):
        return "", history + [{"role": "user", "content": message}]

    theme = gr.themes.Soft(font=["Inter", "system-ui", "sans-serif"])

    with gr.Blocks(title="Insurellm Wiki Agent") as ui:
        gr.Markdown("# 🕸️ Insurellm Wiki Agent\nAsk a question, inspect what the agent read.")

        with gr.Row():
            with gr.Column(scale=1):
                chatbot = gr.Chatbot(label="💬 Conversation", height=600, buttons=["copy"])
                message = gr.Textbox(
                    label="Your Question",
                    placeholder="Ask anything about Insurellm...",
                    show_label=False,
                )

            with gr.Column(scale=1):
                metrics = gr.HTML("<p style='opacity:0.6;'>Ask a question to see metrics.</p>")
                graph = gr.HTML("<p style='opacity:0.6;'>The wiki subgraph will appear here.</p>")
                with gr.Accordion("📄 Retrieved page contents", open=False):
                    pages = gr.Markdown("*nothing retrieved yet*", height=400)

        message.submit(
            put_message_in_chatbot, inputs=[message, chatbot], outputs=[message, chatbot]
        ).then(chat, inputs=chatbot, outputs=[chatbot, metrics, graph, pages])

    ui.launch(inbrowser=True, theme=theme)


if __name__ == "__main__":
    main()
