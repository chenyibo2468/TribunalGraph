import asyncio
import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import perf_counter
from typing import Any
from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import BaseTool

from ..config import Settings, get_today_str
from ..llm.client import extract_token_usage, invoke_structured
from ..mcp_server.client import DecisionCalcMCPClient
from ..rag.hybrid_retriever import HybridRetriever
from ..schemas import TribunalEvent
from ..skills_loader.loader import SkillLoader
from ..tools.web_search import web_search


@dataclass
class TribunalRuntime:
    settings: Settings
    model: Any
    fast_model: Any | None = None
    retriever: HybridRetriever | None = None
    mcp_client: DecisionCalcMCPClient | None = None
    web_search_fn: Callable = web_search
    skill_loader: SkillLoader | None = None
    event_callback: Callable[[TribunalEvent], Any] | None = None
    structured_mode: str = "auto"
    mcp_tools: list[BaseTool] | None = None

    @property
    def fast(self):
        return self.fast_model if self.fast_model is not None else self.model


class EventEmitter:
    def __init__(self, run_id=None, event_callback=None):
        self.run_id = run_id or uuid4().hex
        self.callback = event_callback
        self.seq = 0
        self.total_tokens = {"input": 0, "output": 0}
        self._lock = asyncio.Lock()

    def count(self, usage):
        for key in self.total_tokens:
            self.total_tokens[key] += usage[key]

    async def emit(self, type, node, title, summary, detail=None, tokens=None):
        if node == "quick_advisor":
            detail = {**(detail or {}), "role": node}
            node = "advocate"
        # Keep delivery ordered even when a concurrent agent awaits a slow callback.
        async with self._lock:
            event = TribunalEvent(run_id=self.run_id, seq=self.seq + 1,
                                  timestamp=datetime.now(timezone.utc), type=type, node=node,
                                  title=title, summary=summary, detail=detail or {}, tokens=tokens or {})
            self.seq = event.seq
            self.count(event.tokens.model_dump())
            if self.callback is not None:
                result = self.callback(event)
                if inspect.isawaitable(result):
                    await result
            return event

    async def warning(self, node, exc, **details):
        error = dict(node=node, error_type=type(exc).__name__, message=str(exc)[:400], **details)
        await self.emit("warning", node, "推演降级", f"{node} · {error['message']}", error)
        return error


class _StructuredUsage(BaseCallbackHandler):
    """Read raw chat usage before invoke_structured returns only the parsed schema."""

    def __init__(self, events):
        self.events = events

    def on_llm_end(self, response, **kwargs):
        for batch in response.generations:
            if batch:
                self.events.count(extract_token_usage(getattr(batch[0], "message", None)))


@dataclass
class Session:
    """Mutable resources private to a single graph invocation."""

    runtime: TribunalRuntime
    events: EventEmitter
    started: float = field(default_factory=perf_counter)
    skills: dict[str, str] = field(default_factory=dict)
    tools: dict[str, BaseTool] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)

    def system(self, role, template):
        return SystemMessage(content=template.format(
            today=get_today_str(), skill_instructions=self.skills.get(role, "")))

    async def structured(self, role, template, schema, data, *, fast=False):
        messages = [self.system(role, template),
                    HumanMessage(content=json.dumps(data, ensure_ascii=False))]
        model = self.runtime.fast if fast else self.runtime.model

        async def call(history):
            return await invoke_structured(model, schema, history, self.runtime.structured_mode)

        # Limit the callback to structured calls, including JSON fallback and retries.
        return await RunnableLambda(call).ainvoke(
            messages, config={"callbacks": [_StructuredUsage(self.events)]})
