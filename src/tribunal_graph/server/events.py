from datetime import datetime, timezone
from typing import Literal

from ..schemas import TribunalEvent


def format_sse_event(event: TribunalEvent) -> str:
    return f"data: {event.model_dump_json()}\n\n"


def format_sse_comment(text: str = "keepalive") -> str:
    return f": {text}\n\n"


def build_system_event(
    run_id: str,
    seq: int,
    event_type: Literal["session_started", "stopped", "error", "warning"],
    title: str,
    summary: str,
    detail: dict | None = None,
) -> TribunalEvent:
    return TribunalEvent(
        run_id=run_id, seq=seq, timestamp=datetime.now(timezone.utc), type=event_type,
        node="system", title=title, summary=summary, detail=detail or {},
    )
