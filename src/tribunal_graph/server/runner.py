"""Run a tribunal independently of its SSE consumer and archive the event stream."""

import asyncio
import inspect
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime, timezone
from importlib.util import find_spec
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from ..agents import TribunalRuntime, run_tribunal
from ..config import Settings
from ..llm.client import create_chat_model
from ..mcp_server.client import DecisionCalcMCPClient
from ..rag.hybrid_retriever import HybridRetriever
from ..schemas import TribunalEvent
from ..skills_loader.loader import SkillLoader
from .demo_replay import stream_demo_replay
from .events import build_system_event, format_sse_comment, format_sse_event

log = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
KEEPALIVE_SECONDS = 15


class TribunalStreamRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=1)
    clarification_reply: str | None = None
    pipeline_mode: Literal["auto", "simple", "deep"] = "auto"
    demo_mode: bool = False
    max_concurrent: int = Field(3, ge=1)
    max_rounds: int = Field(2, ge=1)
    use_rag: bool = True
    use_mcp: bool = True
    use_web: bool = True
    enabled_skills: list[str] = Field(default_factory=lambda: [
        "premortem-redteam", "evidence-triangulation", "quantitative-rigor", "verdict-precision",
    ])


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(file.name)
    try:
        with file:
            file.write(content)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class _Run(AsyncIterator[str]):
    """Own the producer even if the client disconnects before reading its first frame."""

    def __init__(self, req: TribunalStreamRequest):
        self.run_id = uuid4().hex
        self.req = req
        self.created_at = datetime.now(timezone.utc).isoformat()
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.events: list[dict] = []
        self.last_seq = 0
        self.task: asyncio.Task
        self.started = self.stopping = self.finished = self.closed = False

    def emit(self, event: TribunalEvent) -> None:
        # A server-side warning may have shifted the graph's local sequence.
        if event.seq != self.last_seq + 1:
            event = event.model_copy(update={"seq": self.last_seq + 1})
        self.events.append(event.model_dump(mode="json"))
        self.last_seq = event.seq
        self.queue.put_nowait(format_sse_event(event))

    def system(self, kind, title, summary, **detail):
        self.emit(build_system_event(self.run_id, self.last_seq + 1, kind, title, summary, detail))

    def stop(self) -> bool:
        if self.stopping or self.finished:
            return False
        self.stopping = True
        # Cancelling an unstarted task would skip its exception handler entirely.
        if self.started:
            self.task.cancel()
        return True

    async def aclose(self) -> None:
        self.closed = True
        self.stop()
        await asyncio.shield(self.task)

    async def __anext__(self) -> str:
        if self.closed:
            raise StopAsyncIteration
        try:
            async with asyncio.timeout(KEEPALIVE_SECONDS):
                frame = await self.queue.get()
        except TimeoutError:
            return format_sse_comment()
        except asyncio.CancelledError:
            await self.aclose()
            raise
        if frame is None:
            self.closed = True
            raise StopAsyncIteration
        return frame

    def record(self) -> dict:
        record = dict(run_id=self.run_id, created_at=self.created_at, **self.req.model_dump(),
                      status="completed", event_count=self.last_seq, events=self.events)
        for event in self.events:
            kind, detail = event["type"], event["detail"]
            if kind == "route_decision":
                record["resolved_mode"] = detail["resolved_mode"]
            elif kind == "scope_clarification" and detail.get("need_clarification"):
                record.update(status="clarification", clarification_question=detail["clarification_question"])
            elif kind == "verdict_complete":
                record.update(detail)
            elif kind in ("error", "stopped"):
                record.update(status=kind, message=event["summary"])
        return record


class TribunalRunManager:
    def __init__(self, settings: Settings, corpus_dir: Path, history_path: Path,
                 runtime_factory=None, demo_step_delay=0.12):
        self.settings = settings
        self.corpus_dir = Path(corpus_dir)
        self.history_path = Path(history_path)
        self.runtime_factory = runtime_factory
        self.demo_step_delay = demo_step_delay
        self.retriever = HybridRetriever(self.corpus_dir)
        self.skill_loader = SkillLoader()
        self._runs: dict[str, _Run] = {}
        self._upload_lock = Lock()
        self._history_lock = Lock()

    def health_info(self) -> dict:
        corpus = self.list_corpus()
        return dict(status="ok", llm_configured=bool(self.settings.llm_api_key),
                    llm_model=self.settings.llm_model,
                    tavily_configured=bool(self.settings.tavily_api_key),
                    rag_doc_count=corpus["doc_count"], rag_chunk_count=corpus["chunk_count"],
                    mcp_ready=find_spec("tribunal_graph.mcp_server.decision_calc_server") is not None,
                    skills=[s.model_dump() for s in self.skill_loader.list_skills()])

    def list_corpus(self) -> dict:
        documents = self.retriever.list_documents()
        return dict(documents=documents, doc_count=len(documents),
                    chunk_count=sum(doc["chunk_count"] for doc in documents))

    def save_upload(self, filename: str, content: bytes) -> dict:
        name = Path(filename.replace("\\", "/")).name
        if (Path(name).suffix.lower() not in {".md", ".txt"} or Path(name).is_reserved()
                or any(c in '<>:"|?*' or ord(c) < 32 for c in name)):
            raise ValueError("请上传文件名有效的 .md 或 .txt 文档。")
        if len(content) > MAX_UPLOAD_BYTES:
            raise ValueError("文档大小不能超过 2 MB。")
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("文档必须使用 UTF-8 编码。") from exc
        if not text.strip():
            raise ValueError("文档内容不能为空。")
        with self._upload_lock:
            _atomic_write(self.corpus_dir / name, content)
            self.retriever.reload()
            return dict(filename=name, **self.list_corpus())

    def start_run(self, req: TribunalStreamRequest) -> tuple[str, AsyncIterator[str]]:
        run = _Run(req)
        self._runs[run.run_id] = run
        run.task = asyncio.create_task(self._produce(run), name=f"tribunal-{run.run_id}")
        return run.run_id, run

    def stop_run(self, run_id: str) -> bool:
        run = self._runs.get(run_id)
        return run.stop() if run else False

    async def _produce(self, run: _Run) -> None:
        run.started = True
        req = run.req
        try:
            if run.stopping:
                raise asyncio.CancelledError
            if req.demo_mode:
                async for event in stream_demo_replay(
                    run.run_id, req.question, pipeline_mode=req.pipeline_mode,
                    enabled_skills=req.enabled_skills, step_delay=self.demo_step_delay,
                ):
                    run.emit(event)
            elif not self.settings.llm_api_key and self.runtime_factory is None:
                run.system("session_started", "推演开始", req.question, **req.model_dump())
                run.system("error", "未配置模型密钥", "请在 .env 或环境变量中配置 LLM_API_KEY、"
                           "DEEPSEEK_API_KEY 或 OPENAI_API_KEY 后重启服务，或选择演示回放模式。")
            else:
                await self._live(run)
        except asyncio.CancelledError:
            run.system("stopped", "推演已中止", "本次推演已取消。")
        except Exception as exc:
            run.system("error", "推演失败", "请检查模型配置与服务连接后重试。",
                       error_type=type(exc).__name__)
        finally:
            run.finished = True
            try:
                await asyncio.to_thread(self._archive, run.record())
            except Exception:
                log.exception("Failed to archive run %s", run.run_id)
                run.system("warning", "历史保存失败", "本次推演未能写入历史记录。", source="history")
            finally:
                self._runs.pop(run.run_id, None)
                run.queue.put_nowait(None)

    async def _live(self, run: _Run) -> None:
        if run.req.use_mcp:
            entered = False
            try:
                async with DecisionCalcMCPClient() as client:
                    entered = True
                    await self._invoke(run, client)
                return
            except Exception as exc:
                if entered:  # Never retry a graph failure as an MCP startup failure.
                    raise
                run.system("session_started", "推演开始", run.req.question, **run.req.model_dump())
                run.system("warning", "MCP 启动失败", "已跳过定量工具与裁决台账，继续推演。",
                           source="mcp", error_type=type(exc).__name__)
        await self._invoke(run, None)

    async def _invoke(self, run: _Run, client: DecisionCalcMCPClient | None) -> None:
        def forward(event: TribunalEvent):
            if event.type != "session_started" or not run.events:
                run.emit(event)

        req = run.req
        context = dict(settings=self.settings, retriever=self.retriever if req.use_rag else None,
                       skill_loader=self.skill_loader, event_callback=forward, mcp_client=client)
        if self.runtime_factory is None:
            runtime = TribunalRuntime(**context, model=create_chat_model(self.settings),
                                      fast_model=create_chat_model(self.settings, fast=True),
                                      structured_mode=self.settings.llm_structured_mode)
        else:
            # Factories may request a subset of the runtime dependencies or none.
            params = inspect.signature(self.runtime_factory).parameters
            if "req" in params:
                context["req"] = req
            if not any(p.kind == p.VAR_KEYWORD for p in params.values()):
                context = {k: v for k, v in context.items() if k in params}
            runtime = self.runtime_factory(**context)
            if inspect.isawaitable(runtime):
                runtime = await runtime
            runtime = replace(runtime, event_callback=forward,
                              mcp_client=runtime.mcp_client or client,
                              retriever=runtime.retriever or (self.retriever if req.use_rag else None))
        options = req.model_dump(exclude={"demo_mode"})
        options["use_mcp"] = client is not None
        await run_tribunal(run_id=run.run_id, runtime=runtime, **options)

    def _read_history(self) -> list[dict]:
        try:
            content = self.history_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        return json.loads(content) if content.strip() else []

    def _archive(self, record: dict) -> None:
        with self._history_lock:
            records = [record, *self._read_history()[:49]]
            _atomic_write(self.history_path, json.dumps(records, ensure_ascii=False).encode("utf-8"))

    def list_history(self) -> list[dict]:
        keys = ("run_id", "created_at", "question", "pipeline_mode", "resolved_mode", "demo_mode",
                "status", "event_count", "duration_sec", "total_tokens")
        with self._history_lock:
            return [{k: r[k] for k in keys if k in r} for r in self._read_history()]

    def get_history(self, run_id: str) -> dict | None:
        with self._history_lock:
            return next((r for r in self._read_history() if r["run_id"] == run_id), None)

    def export_markdown(self, run_id: str) -> str | None:
        record = self.get_history(run_id)
        if record is None:
            return None
        mode = "演示回放模式 · 智剪 SaaS 固定案例" if record["demo_mode"] else "真实推演"
        lines = ["# TribunalGraph 裁决书", "", f"- 运行编号：{run_id}",
                 f"- 时间：{record['created_at']}", f"- 问题：{record['question']}",
                 f"- 模式：{mode} / {record.get('resolved_mode', record['pipeline_mode'])}",
                 f"- 状态：{record['status']}"]
        if record.get("clarification_reply"):
            lines.append(f"- 补充约束：{record['clarification_reply']}")
        body = record.get("verdict_markdown") or record.get("message") or record.get("clarification_question")
        lines.extend(["", body or "本次推演尚未形成裁决。", "", "## 翻转条件", ""])
        lines.extend([f"- {item}" for item in record.get("flip_conditions", [])] or ["暂无。"])
        lines.extend(["", "## 证据清单", ""])
        items = record.get("evidence_items", [])
        for i, item in enumerate(items, 1):
            lines.extend([f"{i}. [{item['source_type']}] {item['title']} · {item['ref']}",
                          f"   {item['snippet']}", ""])
        if not items:
            lines.append("暂无。")
        return "\n".join(lines) + "\n"
