"""Local Gradio playground for the progressive-disclosure wiki agent."""

import json

import gradio as gr
from dotenv import load_dotenv

from agentic_wiki_qa.answer import answer_question

load_dotenv(override=True)


def _as_text(content) -> str:
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return str(content)


def _add_user_message(message: str, history: list[dict]) -> tuple[str, list[dict]]:
    message = message.strip()
    if not message:
        return "", history
    return "", history + [{"role": "user", "content": message}]


def _answer_turn(history: list[dict]) -> tuple[list[dict], str]:
    if not history or history[-1].get("role") != "user":
        return history, "*Ask a question to inspect the agent run.*"

    question = _as_text(history[-1].get("content", ""))
    result = answer_question(question)
    updated = history + [{"role": "assistant", "content": result.answer}]
    details = {
        "model": result.metadata["model"],
        "trace_id": result.metadata["trace_id"],
        "trace_file": result.metadata["trace_file"],
        "pages_read": result.metadata["pages_read"],
        "expanded": result.metadata["expanded"],
        "discovery_triggered": result.metadata["discovery_triggered"],
        "recovery_used": result.metadata["recovery_used"],
        "recovery_pages": result.metadata["recovery_pages"],
        "recovery_searches": result.metadata["recovery_searches"],
        "completeness_checks": result.metadata["checker_decisions"],
        "usage": result.metadata["usage"],
    }
    return updated, "```json\n" + json.dumps(details, indent=2, ensure_ascii=False) + "\n```"


def main() -> None:
    theme = gr.themes.Soft(font=["Inter", "system-ui", "sans-serif"])
    with gr.Blocks(title="Progressive Wiki QA Playground") as app:
        gr.Markdown(
            "# Progressive Wiki QA Playground\n"
            "Ask one question at a time and inspect how the Agents SDK browses the local wiki. "
            "OpenAI Platform traces are available under **Logs → Agents**."
        )
        with gr.Row():
            with gr.Column(scale=3):
                chatbot = gr.Chatbot(label="Agent conversation", height=620, buttons=["copy"])
                message = gr.Textbox(
                    label="Question",
                    placeholder="Ask a question about Insurellm…",
                    show_label=False,
                )
            with gr.Column(scale=2):
                run_details = gr.Markdown(
                    "*Run details will appear here after your first question.*",
                    label="Latest agent run",
                    container=True,
                )

        message.submit(
            _add_user_message, inputs=[message, chatbot], outputs=[message, chatbot]
        ).then(_answer_turn, inputs=chatbot, outputs=[chatbot, run_details])

    app.launch(inbrowser=True, server_name="127.0.0.1", theme=theme)


if __name__ == "__main__":
    main()
