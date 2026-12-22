"""Offline REST, SSE and producer-lifetime checks for the FastAPI application."""

import asyncio
import json
import runpy

import httpx
import pytest

from tribunal_graph import config
from tribunal_graph.agents import TribunalRuntime
from tribunal_graph.config import Settings
from tribunal_graph.schemas import TribunalEvent
from tribunal_graph.server import runner
from test_graph_unit import FakeLLM

STREAM = "/api/tribunal/stream"
UPLOAD = "/api/corpus/upload"
QUESTION = "智剪项目能否立项？"
LIVE = dict(question=QUESTION, pipeline_mode="deep", demo_mode=False, use_mcp=False, use_web=False)


@pytest.fixture
def model():
    return FakeLLM()


@pytest.fixture
def app(tmp_path, monkeypatch, model):
    for flag in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        monkeypatch.setenv(flag, "false")
    settings = Settings(_env_file=None, llm_api_key="", deepseek_api_key="", openai_api_key="",
                        tavily_api_key="", embedding_api_key="", llm_model="offline-test",
                        max_tool_calls_per_agent=4, max_debate_rounds=2)
    # main creates a default app at import time. Isolate that scan too, without
    # leaving a cached main module pointing at a previous test's directory.
    with monkeypatch.context() as patch:
        patch.setattr(config, "ROOT", tmp_path)
        patch.setattr(config, "Settings", lambda: settings)
        create_app = runpy.run_module("tribunal_graph.server.main")["create_app"]

    def runtime_factory(**context):
        return TribunalRuntime(model=model, **context)

    return create_app(settings=settings, corpus_dir=tmp_path / "corpus",
                      history_path=tmp_path / "history.json", demo_step_delay=0,
                      runtime_factory=runtime_factory if model is not None else None)


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as session:
        yield session
    assert not app.state.manager._runs


def parse_events(run_id, text):
    assert run_id and text.endswith("\n\n")
    events = []
    for frame in text.removesuffix("\n\n").split("\n\n"):
        if frame.startswith(":"):  # SSE keepalive
            continue
        assert frame.startswith("data:")
        event = TribunalEvent.model_validate_json(frame.removeprefix("data:"))
        assert event.run_id == run_id
        assert event.seq == len(events) + 1
        events.append(event)
    assert events and events[0].type == "session_started"
    assert sum(e.type == "session_started" for e in events) == 1
    return events


async def stream(client, **options):
    async with asyncio.timeout(10):
        response = await client.post(STREAM, json={**LIVE, **options})
    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] == "text/event-stream"
    return parse_events(response.headers["x-tribunal-run-id"], response.text)


async def history_detail(client, run_id, status):
    response = await client.get(f"/api/history/{run_id}")
    assert response.status_code == 200
    record = response.json()
    assert record["run_id"] == run_id and record["status"] == status
    assert record["question"] == QUESTION
    assert record["event_count"] == len(record["events"]) > 0
    return record


async def test_health_empty_corpus_and_placeholder(client):
    response = await client.get("/api/health")
    assert response.status_code == 200
    health = response.json()
    assert health["status"] == "ok" and health["llm_model"] == "offline-test"
    assert health["llm_configured"] is health["tavily_configured"] is False
    assert health["rag_doc_count"] == health["rag_chunk_count"] == 0
    assert health["mcp_ready"] is True
    assert isinstance(health["skills"], list) and health["skills"]
    corpus = await client.get("/api/corpus")
    assert corpus.status_code == 200
    assert corpus.json() == dict(documents=[], doc_count=0, chunk_count=0)
    root = await client.get("/")
    assert root.status_code == 200
    assert "前端尚未部署" in root.json()["message"]


async def test_upload_reloads_corpus(client, tmp_path):
    documents = {}
    for name, text, chunks in [("计划.md", "# 智剪\n开发计划\n## 预算\n费用上限三万元", 2),
                               ("timeline.txt", "工期上限十二周", 1)]:
        content = text.encode()
        response = await client.post(UPLOAD, files={"file": (name, content)})
        assert response.status_code == 200 and response.json()["filename"] == name
        path = tmp_path / "corpus" / name
        assert path.read_bytes() == content
        documents[str(path)] = chunks
        corpus = (await client.get("/api/corpus")).json()
        assert corpus["doc_count"] == len(documents)
        assert corpus["chunk_count"] == sum(documents.values())
        assert {d["source_path"]: d["chunk_count"] for d in corpus["documents"]} == documents
        health = (await client.get("/api/health")).json()
        assert health["rag_doc_count"] == len(documents)
        assert health["rag_chunk_count"] == sum(documents.values())


@pytest.mark.parametrize("name,content", [
    ("a.pdf", b"pdf"), ("a.exe", b"exe"), ("a.md", b""), ("a.txt", b" \t\r\n"),
    ("a.txt", b"\xff\xfe"), ("a.md", b"x" * (2 * 1024 * 1024 + 1)),
], ids=["pdf", "exe", "empty", "whitespace", "non-utf8", "over-2mb"])
async def test_invalid_upload_is_not_saved(client, tmp_path, name, content):
    response = await client.post(UPLOAD, files={"file": (name, content)})
    assert response.status_code == 400
    assert not any(p.is_file() for p in tmp_path.rglob("*"))
    assert (await client.get("/api/corpus")).json()["doc_count"] == 0


@pytest.mark.parametrize("filename", ["../evil.md", r"..\evil.md"])
async def test_upload_confines_filename(client, tmp_path, filename):
    response = await client.post(UPLOAD, files={"file": (filename, b"sample")})
    assert response.status_code in (200, 400)
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    if response.status_code == 400:
        assert not files
    else:
        assert files == [tmp_path / "corpus" / "evil.md"]
        assert files[0].read_bytes() == b"sample"


@pytest.mark.parametrize("mode", ["deep", "simple"])
async def test_demo_stream_and_archive(client, mode):
    events = await stream(client, demo_mode=True, pipeline_mode=mode)
    assert events[0].detail["demo_mode"] is True and "演示回放模式" in events[0].title
    assert [e.type for e in events[-2:]] == ["claim_verified", "verdict_complete"]
    assert next(e.detail["resolved_mode"] for e in events if e.type == "route_decision") == mode
    roles = {e.detail["role"] for e in events if e.type == "agent_started"}
    assert roles == ({"quick_advisor"} if mode == "simple" else {"advocate", "red_team", "auditor"})
    record = await history_detail(client, events[0].run_id, "completed")
    assert record["demo_mode"] is True and record["resolved_mode"] == mode
    assert record["events"] == [e.model_dump(mode="json") for e in events]


@pytest.mark.parametrize("model", [None])
async def test_missing_key_streams_guidance_and_archives_error(client):
    events = await stream(client)
    assert [e.type for e in events] == ["session_started", "error"]
    assert "配置" in events[-1].summary and "LLM_API_KEY" in events[-1].summary
    record = await history_detail(client, events[0].run_id, "error")
    assert record["message"] == events[-1].summary


async def test_live_deep_uses_uploaded_evidence(client):
    content = "智剪项目预算上限三万元。"
    upload = await client.post(UPLOAD, files={"file": ("budget.md", content.encode())})
    assert upload.status_code == 200
    events = await stream(client)
    stages = ["scope_clarification", "route_decision", "supervisor_dispatch",
              "cross_exam_started", "claim_verified", "verdict_complete"]
    assert [e.type for e in events if e.type in stages] == stages
    assert not any(e.type in ("warning", "error") for e in events)
    assert {e.detail["source"] for e in events if e.type == "tool_registered"} == {"builtin", "rag"}
    assert events[-2].detail["verified"] == 1
    assert events[-1].type == "verdict_complete"
    record = await history_detail(client, events[0].run_id, "completed")
    assert record["demo_mode"] is False and record["resolved_mode"] == "deep"
    assert record["verdict_markdown"] == events[-1].detail["verdict_markdown"]
    assert record["evidence_items"][0]["snippet"] == content


async def test_live_clarification_stops_before_routing(client, model):
    model.clarify = True
    events = await stream(client)
    assert events[-1].type == "scope_clarification"
    assert events[-1].detail["need_clarification"] is True
    assert not any(e.type in ("route_decision", "verdict_complete") for e in events)
    record = await history_detail(client, events[0].run_id, "clarification")
    assert record["clarification_question"] == events[-1].detail["clarification_question"] == "预算多少？"


async def test_mcp_startup_warning_preserves_sequence(client, monkeypatch):
    async def unavailable(self):
        raise OSError("offline MCP")

    monkeypatch.setattr(runner.DecisionCalcMCPClient, "__aenter__", unavailable)
    events = await stream(client, use_mcp=True, use_rag=False)
    assert events[1].type == "warning" and events[1].detail["source"] == "mcp"
    assert events[1].detail["error_type"] == "OSError"
    assert events[-1].type == "verdict_complete"
    await history_detail(client, events[0].run_id, "completed")


async def test_disconnect_before_first_frame(app, client):
    manager = app.state.manager
    run_id, frames = manager.start_run(runner.TribunalStreamRequest(**LIVE))
    # Close before yielding control to the newly scheduled producer.
    async with asyncio.timeout(10):
        await frames.aclose()
    assert run_id not in manager._runs
    record = await history_detail(client, run_id, "stopped")
    assert [e["type"] for e in record["events"]] == ["stopped"]


@pytest.mark.parametrize("action", ["stop", "disconnect", "disconnect_during_send"])
async def test_interrupt_running_stream(app, client, model, monkeypatch, action):
    # Hold the model inside the graph until the server cancels it. No timing
    # assumptions about how quickly an offline run would otherwise finish.
    entered, cancelled, first_frame = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def block(messages):
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(model, "with_structured_output", lambda schema, method: block)

    # HTTPX buffers ASGI responses until EOF. Drive this request directly so
    # http.disconnect can arrive while the response is still being written.
    scope = dict(type="http", asgi={"version": "3.0", "spec_version": "2.3"},
                 method="POST", path=STREAM, query_string=b"",
                 headers=[(b"content-type", b"application/json")])
    incoming = asyncio.Queue()
    incoming.put_nowait(dict(type="http.request", body=json.dumps(LIVE).encode()))
    sent = []

    async def send(message):
        sent.append(message)
        if message.get("body"):
            first_frame.set()
            if action == "disconnect_during_send":
                await asyncio.Event().wait()

    manager = app.state.manager
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        response = group.create_task(app(scope, incoming.get, send))
        await first_frame.wait()
        await entered.wait()
        assert sent[0]["status"] == 200
        run_id = httpx.Headers(sent[0]["headers"])["x-tribunal-run-id"]
        producer = manager._runs[run_id].task
        assert not producer.done()
        stop_url = f"/api/tribunal/stop/{run_id}"
        if action == "stop":
            stop = await client.post(stop_url)
            assert stop.status_code == 200
            assert stop.json() == dict(run_id=run_id, stopped=True)
        else:
            incoming.put_nowait(dict(type="http.disconnect"))
        await response
        # A disconnected request can exit before the shielded archive finishes.
        await asyncio.shield(producer)

    assert cancelled.is_set() and producer.done() and run_id not in manager._runs
    record = await history_detail(client, run_id, "stopped")
    assert record["events"][-1]["type"] == "stopped"
    assert (await client.post(stop_url)).json() == dict(run_id=run_id, stopped=False)
    if action == "stop":
        assert sent[-1]["type"] == "http.response.body" and not sent[-1].get("more_body", False)
        events = parse_events(run_id, b"".join(m["body"] for m in sent[1:]).decode())
        assert events[-1].type == "stopped"
        assert record["events"] == [e.model_dump(mode="json") for e in events]


@pytest.mark.parametrize("model", [None])
async def test_history_keeps_newest_50_summaries(client, tmp_path):
    # Short, keyless streams exercise the actual archive writer on every run.
    ids = []
    for i in range(51):
        events = await stream(client, question=f"第 {i} 次推演")
        ids.append(events[0].run_id)
    response = await client.get("/api/history")
    assert response.status_code == 200
    summaries = response.json()
    assert len(summaries) == 50
    newest = list(reversed(ids[-50:]))
    assert [s["run_id"] for s in summaries] == newest
    assert summaries[0]["question"] == "第 50 次推演"
    assert all("events" not in s and s["event_count"] == 2 for s in summaries)
    assert (await client.get(f"/api/history/{ids[0]}")).status_code == 404
    stored = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert [r["run_id"] for r in stored] == newest


async def test_export_markdown(client):
    events = await stream(client, demo_mode=True)
    run_id = events[0].run_id
    verdict = events[-1].detail
    response = await client.post(f"/api/export/{run_id}")
    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] == "text/markdown"
    assert response.headers["content-disposition"] == f'attachment; filename="tribunal_{run_id}.md"'
    body, sections = response.text.split("## 翻转条件")
    flips, evidence = sections.split("## 证据清单")
    assert QUESTION in body and verdict["verdict_markdown"] in body
    assert verdict["flip_conditions"] and verdict["evidence_items"]
    for condition in verdict["flip_conditions"]:
        assert condition in flips
    for item in verdict["evidence_items"]:
        assert all(item[key] in evidence for key in ("title", "ref", "snippet"))


async def test_missing_history_and_export(client):
    assert (await client.get("/api/history/missing")).status_code == 404
    assert (await client.post("/api/export/missing")).status_code == 404
