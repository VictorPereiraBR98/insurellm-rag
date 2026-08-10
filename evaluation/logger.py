"""
Per-question JSONL logs from an evaluation run, for understanding WHY a
backend scored the way it did on a category - not just the aggregate number.

Every field logged is data the run already produced (retrieved doc paths,
judge feedback, token usage already attached to the LLM responses) - logging
makes zero extra LLM calls. Full page content is deliberately not logged
(it's already sitting in wiki-vault/ or knowledge-base/ at the given path);
only sources and sizes are, to keep log files small and cheap to re-read.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = Path(__file__).parent / "logs"


def new_log_path(backend: str, mode: str) -> Path:
    """One file per run: evaluation/logs/<timestamp>_<backend>_<mode>.jsonl"""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    safe_backend = backend.lower().replace(" ", "_")
    return LOG_DIR / f"{stamp}_{safe_backend}_{mode}.jsonl"


def append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    path = LOG_DIR / "_selfcheck.jsonl"
    path.unlink(missing_ok=True)
    append(path, {"question": "test", "category": "demo"})
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["category"] == "demo"
    path.unlink()
    print("OK")
