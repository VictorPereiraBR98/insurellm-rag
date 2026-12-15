"""Persist full Agents SDK traces as shareable JSON files."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents.tracing import TracingProcessor

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TRACE_DIR = PROJECT_ROOT / "evaluation" / "traces"


class JsonTraceArchive(TracingProcessor):
    """Collect completed spans and write one JSON document per workflow trace."""

    def __init__(self, directory: Path = TRACE_DIR):
        self.directory = directory
        self._lock = threading.Lock()
        self._traces: dict[str, dict[str, Any]] = {}

    def on_trace_start(self, trace) -> None:
        metadata = trace.export() or {}
        with self._lock:
            self._traces[trace.trace_id] = {
                "trace_id": trace.trace_id,
                "workflow_name": trace.name,
                "metadata": metadata.get("metadata") or {},
                "group_id": metadata.get("group_id"),
                "started_at": datetime.now(timezone.utc).isoformat(),
                "spans": [],
            }

    def on_trace_end(self, trace) -> None:
        with self._lock:
            record = self._traces.pop(trace.trace_id, None)
        if record is None:
            return
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.directory / f"{trace.trace_id}.json"
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(record, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        temporary.replace(target)

    def on_span_start(self, span) -> None:
        pass

    def on_span_end(self, span) -> None:
        exported = span.export()
        if exported is None:
            return
        with self._lock:
            record = self._traces.get(span.trace_id)
            if record is not None:
                record["spans"].append(exported)

    def shutdown(self) -> None:
        self.force_flush()

    def force_flush(self) -> None:
        # Spans are written synchronously when their enclosing trace ends.
        return None
