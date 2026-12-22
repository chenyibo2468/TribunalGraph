import asyncio
import json
from collections import defaultdict
from datetime import timedelta

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from tribunal_graph.agents import TribunalRuntime, build_tribunal_graph, run_tribunal
from tribunal_graph.agents.prompts import COMPRESS_PROMPT
from tribunal_graph.agents.specialist import PROMPTS
from tribunal_graph.config import ROOT, Settings
from tribunal_graph.mcp_server.client import DecisionCalcMCPClient
from tribunal_graph.rag.hybrid_retriever import HybridRetriever
from tribunal_graph.schemas import TribunalEvent
from tribunal_graph.skills_loader.loader import SkillLoader

SKILLS = ["premortem-redteam", "evidence-triangulation", "quantitative-rigor", "verdict-precision"]
DISPUTES = [dict(topic="成本", attacker="red_team", defender="advocate", challenge="超支怎么办？"),
            dict(topic="收益", attacker="advocate", defender="red_team", challenge="付费率可靠吗？")]
QUESTION = "智剪项目能否立项？"


class FakeLLM:
    def __init__(self):
        self.clarify = False
        self.route = "deep"
        self.review = dict(need_cross_examination=True, disputes=DISPUTES)
        self.calls = defaultdict(list)
        self.tools = {}
        self.fail = {}
        self.active = [0, 0]
        self.peak = [0, 0]
        self.repeat = False

    def with_structured_output(self, schema, method):
        assert method == "function_calling"

        async def respond(messages):
            name = schema.__name__
            self.calls[name].append(messages)
            if name == "ScopeDecision":
                return dict(need_clarification=self.clarify, clarification_question="预算多少？",
                            case_brief="" if self.clarify else QUESTION)
            if name == "RouteDecision":
                return dict(resolved_mode=self.route, confidence=.85, reason="测试分流")
            if name == "SupervisorReview":
                return self.review
            if name == "VerificationSummary":
                items = json.loads(messages[-1].content)["evidence_items"]
                return dict(total_claims=99, verified=50, disputed=2, unverified=1, checks=[
                    dict(claim="工期", status="verified", evidence_ref=items[0]["ref"] if items else ""),
                    dict(claim="未知来源", status="verified", evidence_ref="不存在"),
                    dict(claim="收益", status="disputed")])
            if name == "Verdict":
                return dict(verdict_markdown="## 一、最终裁决与置信度\n暂缓，80%",
                            flip_conditions=["成本降到 3 万元", "工期少于 12 周", "付费率超过 5%"],
                            confidence=.8)
            raise AssertionError(name)
        return respond

    def bind_tools(self, tools):
        # Like a real binding, the tool list belongs only to this invocation.
        class Bound:
            async def ainvoke(_, messages):
                return await self.answer(messages, {t.name for t in tools})
        return Bound()

    async def ainvoke(self, messages):
        return await self.answer(messages, set())

    async def answer(self, messages, tools):
        role = next(k for k, template in PROMPTS.items() if template.split("你是")[-1][:8]
                    in messages[0].content)
        cross = int("第二轮定向质证" in messages[1].content)
        compress = messages[-1].content == COMPRESS_PROMPT
        self.calls[role].append(messages)
        if compress:
            return AIMessage(content=f"{role}的{'质证回应' if cross else '独立草稿'}",
                             usage_metadata=dict(input_tokens=3, output_tokens=2, total_tokens=5))
        self.tools[role] = tools
        if role in self.fail:
            raise self.fail[role]
        self.active[cross] += 1
        self.peak[cross] = max(self.peak[cross], self.active[cross])
        try:
            await asyncio.sleep(.01)
        finally:
            self.active[cross] -= 1
        name, args = {
            "advocate": ("rag_search", {"query": "智剪", "top_k": 1}),
            "red_team": ("web_search_tool", {"query": "公开基准"}),
            "auditor": ("timeline_budget_audit", dict(
                tasks=[dict(name="研发", budget=40000, weeks=12)], max_weeks=16, max_budget=35000)),
            "quick_advisor": ("web_search_tool", {"query": "公开基准"}),
        }[role]
        calls = []
        if self.repeat or (name in tools and not isinstance(messages[-1], ToolMessage)):
            calls = [dict(name=name, args=args, id=f"call-{len(messages)}-{n}")
                     for n in range(3 if self.repeat else 1)]
        return AIMessage(content=f"{role}的私有记录", tool_calls=calls,
                         usage_metadata=dict(input_tokens=2, output_tokens=1, total_tokens=3))


@tool
async def timeline_budget_audit(tasks: list[dict], max_weeks: int, max_budget: float):
    """测试审计。"""
    return dict(is_feasible=False, max_weeks=max_weeks)


async def public_search(query, max_results):
    return dict(ok=True, results=[dict(url="https://example.org/ref", title="公开基准", snippet=query)])


@pytest.fixture(scope="module")
def retriever():
    return HybridRetriever(ROOT / "data" / "corpus")


@pytest.fixture
def runtime(retriever):
    settings = Settings(_env_file=None, llm_api_key="", openai_api_key="", deepseek_api_key="",
                        max_tool_calls_per_agent=4, max_debate_rounds=2)
    return TribunalRuntime(settings, FakeLLM(), retriever=retriever, skill_loader=SkillLoader(),
                           web_search_fn=public_search, mcp_tools=[timeline_budget_audit],
                           event_callback=None)


async def test_clarification_then_resume(runtime):
    runtime.model.clarify = True
    events = []
    runtime.event_callback = events.append
    first = await run_tribunal(QUESTION, runtime=runtime)
    assert first["need_clarification"] and first["clarification_question"] == "预算多少？"
    assert events[-1].type == "scope_clarification"
    assert "final_verdict" not in first and list(runtime.model.calls) == ["ScopeDecision"]
    second = await run_tribunal(QUESTION, runtime=runtime, clarification_reply="3万元",
                                pipeline_mode="simple")
    assert not second["need_clarification"] and second["final_verdict"]
    assert QUESTION in second["case_brief"] and "3万元" in second["case_brief"]
    assert "3万元" in runtime.model.calls["ScopeDecision"][-1][-1].content


async def test_structured_retry_usage_and_fast_model(runtime):
    usage = dict(input_tokens=10, output_tokens=4, total_tokens=14)
    runtime.fast_model = FakeMessagesListChatModel(responses=[
        AIMessage(content="invalid", usage_metadata=usage),
        AIMessage(content='{"need_clarification":true}', usage_metadata=usage),
    ])
    runtime.structured_mode = "json"
    result = await run_tribunal(QUESTION, runtime=runtime)
    assert result["need_clarification"] and not runtime.model.calls
    assert result["total_tokens"] == {"input": 20, "output": 8}


@pytest.mark.parametrize("mode", ["simple", "auto"])
async def test_simple_advisor(runtime, mode):
    runtime.model.route = "simple"
    events = []
    runtime.event_callback = events.append
    result = await run_tribunal(QUESTION, runtime=runtime, pipeline_mode=mode)
    assert result["resolved_mode"] == "simple" and result["quick_advisor_brief"]
    assert not result["errors"] and "SupervisorReview" not in runtime.model.calls
    assert ("RouteDecision" in runtime.model.calls) == (mode == "auto")
    route = next(e for e in events if e.type == "route_decision")
    assert route.detail == dict(requested_mode=mode, resolved_mode="simple",
                                confidence=.85 if mode == "auto" else 1.0,
                                reason="测试分流" if mode == "auto" else "用户手动指定模式")
    agent = [e for e in events if e.type.startswith(("agent_", "tool_")) and e.type != "tool_registered"]
    assert agent and all(e.node == "advocate" and e.detail["role"] == "quick_advisor" for e in agent)
    assert [e.type for e in events[-2:]] == ["claim_verified", "verdict_complete"]


async def test_deep_concurrency_isolation_evidence_and_event_contract(runtime):
    events = []

    async def collect(event):
        await asyncio.sleep(0)
        events.append(event)

    runtime.event_callback = collect
    result = await run_tribunal(QUESTION, runtime=runtime, max_concurrent=2, enabled_skills=SKILLS)
    model = runtime.model
    assert not result["errors"]
    assert result["resolved_mode"] == "deep" and result["round_index"] == 2
    assert model.peak == [2, 2]
    for role in ("advocate", "red_team", "auditor"):
        assert result[f"{role}_brief"] == f"{role}的独立草稿"
        for messages in model.calls[role]:
            if "第二轮" not in messages[1].content:
                for other in set(PROMPTS) - {role}:
                    assert other + "的私有记录" not in str(messages)
                    assert other + "的独立草稿" not in str(messages)
        assert ("timeline_budget_audit" in model.tools[role]) == (role == "auditor")
    assert result["cross_exam_notes"] == ["advocate：advocate的质证回应", "red_team：red_team的质证回应"]
    assert len(result["evidence_items"]) == 5
    for schema in ("VerificationSummary", "Verdict"):
        record = json.loads(model.calls[schema][0][-1].content)
        assert record["cross_exam_notes"] == result["cross_exam_notes"]
    assert [i["number"] for i in record["evidence_items"]] == [1, 2, 3]
    assert [i["source_type"] for i in record["evidence_items"]] == ["rag", "web", "mcp"]
    assert result["verdict_confidence"] == .8 and len(result["flip_conditions"]) == 3
    summary = result["verification_summary"]
    assert summary["total_claims"] == len(summary["checks"]) == 3
    assert summary["verified"] == summary["unverified"] == summary["disputed"] == 1
    assert all(isinstance(e, TribunalEvent) and TribunalEvent.model_validate_json(e.model_dump_json()) == e
               and e.run_id == result["run_id"] and e.timestamp.utcoffset() == timedelta(0) for e in events)
    assert [e.seq for e in events] == list(range(1, result["event_count"] + 1))
    assert events[0].type == "session_started" and events[-1].type == "verdict_complete"
    assert {"skill_loaded", "tool_registered", "scope_clarification", "route_decision",
            "supervisor_dispatch", "agent_started", "agent_thought", "tool_start", "tool_end",
            "agent_compressed", "cross_exam_started", "claim_verified"} <= {e.type for e in events}
    assert next(e.detail for e in events if e.type == "claim_verified") == summary
    assert events[-1].detail["total_tokens"] == result["total_tokens"] == dict(input=35, output=20)
    assert {e.detail["source"] for e in events if e.type == "tool_registered"} == {
        "builtin", "web", "rag", "mcp"}


async def test_role_skills(runtime):
    events = []
    runtime.event_callback = events.append
    await run_tribunal(QUESTION, runtime=runtime, pipeline_mode="deep", enabled_skills=SKILLS)
    assert {e.detail["skill_id"] for e in events if e.type == "skill_loaded"} == set(SKILLS)
    for meta, body in runtime.skill_loader.load_skills(SKILLS):
        for role, calls in runtime.model.calls.items():
            target = "judge" if role == "Verdict" else role
            assert all((body in messages[0].content) == (target in meta.target_roles)
                       for messages in calls)


@pytest.mark.parametrize("limit,need,disputes", [(1, True, DISPUTES), (2, False, DISPUTES), (2, True, [])])
async def test_skip_cross_exam(runtime, limit, need, disputes):
    runtime.model.review = dict(need_cross_examination=need, disputes=disputes)
    result = await run_tribunal(QUESTION, runtime=runtime, pipeline_mode="deep", max_rounds=limit)
    assert "RouteDecision" not in runtime.model.calls
    assert result["round_index"] == 1 and not result["cross_exam_notes"] and result["final_verdict"]


async def test_agent_failure(runtime):
    runtime.model.fail["red_team"] = RuntimeError("离线角色故障")
    result = await run_tribunal(QUESTION, runtime=runtime, pipeline_mode="deep")
    assert result["errors"][0]["role"] == "red_team" and "降级" in result["red_team_brief"]
    assert result["advocate_brief"] and result["auditor_brief"] and result["final_verdict"]


async def test_late_failure_keeps_completed_evidence(runtime):
    async def fail_after_search(query, max_results):
        runtime.model.fail["red_team"] = RuntimeError("检索后处理失败")
        return await public_search(query, max_results)

    runtime.web_search_fn = fail_after_search
    result = await run_tribunal(QUESTION, runtime=runtime, pipeline_mode="deep", max_rounds=1)
    assert "降级" in result["red_team_brief"]
    assert any(i["ref"] == "https://example.org/ref" for i in result["evidence_items"])
    assert result["final_verdict"]


async def test_skill_reloaded_between_runs(runtime, tmp_path):
    path = tmp_path / "local" / "SKILL.md"
    path.parent.mkdir()
    runtime.skill_loader = SkillLoader(tmp_path)
    graph = build_tribunal_graph(runtime)
    for body in ("初始规范", "更新规范"):
        path.write_text("---\nid: local\nname: 热更新\ndescription: 临时测试\n"
                        "target_roles: [quick_advisor]\n---\n" + body, encoding="utf-8")
        await graph.ainvoke(dict(question=QUESTION, pipeline_mode="simple", enabled_skills=["local"]))
        prompt = runtime.model.calls["quick_advisor"][-1][0].content
        assert body in prompt
    assert "初始规范" not in prompt


async def test_tools_and_ledger_failure(runtime):
    @tool
    async def record_verdict_ledger(case_id: str, question: str, verdict: str,
                                    confidence: float, flip_condition: str):
        """测试台账。"""
        raise RuntimeError("写入失败")

    async def offline(**kwargs):
        raise RuntimeError("检索超时")

    runtime.web_search_fn = offline
    runtime.mcp_tools.append(record_verdict_ledger)
    events = []
    runtime.event_callback = events.append
    result = await run_tribunal(QUESTION, runtime=runtime, pipeline_mode="simple")
    assert result["final_verdict"] and not result["evidence_items"]
    assert "record_verdict_ledger" not in runtime.model.tools["quick_advisor"]
    assert [e["tool"] for e in result["errors"]] == ["web_search_tool", "record_verdict_ledger"]
    assert sum(e.type == "tool_end" and not e.detail["ok"] for e in events) == 2
    assert sum(e.type == "warning" for e in events) == 2
    message = runtime.model.calls["quick_advisor"][1][-1]
    assert isinstance(message, ToolMessage) and json.loads(message.content)["ok"] is False


async def test_tool_budget_and_switches(runtime):
    runtime.model.repeat = True
    events = []
    runtime.event_callback = events.append
    result = await run_tribunal(QUESTION, runtime=runtime, pipeline_mode="simple",
                                use_web=False, use_mcp=False, use_rag=False)
    assert runtime.model.tools["quick_advisor"] == {"think_tool"}
    assert len(result["errors"]) == sum(e.type == "tool_start" for e in events) == 4
    assert not result["evidence_items"] and result["final_verdict"]


@pytest.mark.parametrize("cancel", ["agent", "tool"])
async def test_cancel_propagates(runtime, cancel):
    async def cancelled(**kwargs):
        raise asyncio.CancelledError()

    if cancel == "agent":
        runtime.model.fail["red_team"] = asyncio.CancelledError()
    else:
        runtime.web_search_fn = cancelled
    with pytest.raises(asyncio.CancelledError):
        await run_tribunal(QUESTION, runtime=runtime, pipeline_mode="deep")
    assert "Verdict" not in runtime.model.calls


async def test_compiled_graph_reusable(runtime):
    graph = build_tribunal_graph(runtime)
    outputs = await asyncio.gather(*(graph.ainvoke(dict(question=QUESTION, pipeline_mode="simple",
                                                        use_web=enabled)) for enabled in (True, False)))
    assert outputs[0]["run_id"] != outputs[1]["run_id"]
    assert outputs[0]["evidence_items"] and not outputs[1]["evidence_items"]
    assert all("_session" not in out for out in outputs)


async def test_external_stop_during_web_search(runtime):
    started, finished = asyncio.Event(), asyncio.Event()

    async def blocking(**kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            finished.set()

    runtime.web_search_fn = blocking
    task = asyncio.create_task(run_tribunal(QUESTION, runtime=runtime, pipeline_mode="simple"))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set() and "Verdict" not in runtime.model.calls


async def test_real_stdio_audit_and_ledger(runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("VERDICT_LEDGER_DB", str(tmp_path / "graph.db"))
    async with DecisionCalcMCPClient() as client:
        runtime.mcp_tools = None
        runtime.mcp_client = client
        result = await run_tribunal(QUESTION, runtime=runtime, pipeline_mode="deep",
                                    max_rounds=1, use_web=False)
        assert not result["errors"]
        audit = next(i for i in result["evidence_items"] if i["source_type"] == "mcp")
        assert audit["ref"] == "timeline_budget_audit"
        assert json.loads(audit["snippet"])["total_budget"] == 40000
        ledger = await client.call_tool("query_verdict_ledger", {"keyword": result["run_id"]})
        assert ledger["count"] == 1
        row = ledger["records"][0]
        assert row["verdict"] == result["final_verdict"]
        assert row["flip_condition"].splitlines() == result["flip_conditions"]
