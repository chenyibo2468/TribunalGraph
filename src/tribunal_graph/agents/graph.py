import asyncio
from time import perf_counter
from typing import Literal

from langgraph.graph import END, START, StateGraph

from ..skills_loader.loader import SkillLoader
from .runtime import EventEmitter, Session, TribunalRuntime
from .scope_router import cost_router, scope_clarify
from .state import TribunalState
from .supervisor import cross_examination, quick_advisor, supervisor_review, supervisor_round1
from .tools import register_tools
from .verifier_judge import citation_verifier, final_verdict


class _Internal(TribunalState, total=False):
    # Private LangGraph channels, excluded from the public state and event payloads.
    _session: Session
    need_cross_examination: bool


async def _start(state: TribunalState, session: Session):
    runtime, events = session.runtime, session.events
    settings = runtime.settings
    initial = dict(run_id=events.run_id, pipeline_mode=state.get("pipeline_mode", "auto"),
                   max_concurrent=state.get("max_concurrent", settings.max_concurrent_agents),
                   max_rounds=state.get("max_rounds", settings.max_debate_rounds), round_index=0,
                   use_web=state.get("use_web", True), use_mcp=state.get("use_mcp", True),
                   use_rag=state.get("use_rag", True), enabled_skills=state.get("enabled_skills", []))
    if not state.get("question", "").strip():
        raise ValueError("决策问题不能为空")
    if initial["pipeline_mode"] not in ("auto", "simple", "deep"):
        raise ValueError("推演模式必须是 auto、simple 或 deep")
    if min(initial["max_concurrent"], initial["max_rounds"]) < 1:
        raise ValueError("最大并发和轮次必须为正整数")
    await events.emit("session_started", "system", "推演开始", state["question"], initial.copy())
    errors = []
    if initial["enabled_skills"]:
        loader = runtime.skill_loader or SkillLoader()
        try:
            loaded = loader.load_skills(initial["enabled_skills"])
        except Exception as exc:
            errors.append(await events.warning("system", exc, source="skills"))
            loaded = []
        for meta, body in loaded:
            for role in meta.target_roles:
                session.skills[role] = (session.skills.get(role, "") + "\n\n" + body).strip()
            await events.emit("skill_loaded", "system", "载入角色规范", meta.name,
                              dict(skill_id=meta.id, name=meta.name, path=meta.path,
                                   target_roles=meta.target_roles, content_preview=body[:160]))
    errors.extend(await register_tools(session, initial))
    return dict(**initial, errors=errors)


def build_tribunal_graph(runtime: TribunalRuntime):
    """Compile once. Every invocation starts its own event stream and tool registry."""
    graph = StateGraph(TribunalState)

    async def start(state: TribunalState):
        session = Session(runtime, EventEmitter(state.get("run_id"), runtime.event_callback))
        initial = await _start(state, session)
        decision = await scope_clarify(state, session)
        return dict(**initial, **decision, _session=session)

    def bind(node):
        async def step(state: _Internal):
            return await node(state, state["_session"])
        return step

    def needs_exam(state: _Internal):
        return (state["round_index"] < state["max_rounds"] and state["need_cross_examination"]
                and bool(state["disputes"]))

    graph.add_node("scope_clarify", start)
    for node in (cost_router, quick_advisor, supervisor_round1, supervisor_review,
                 cross_examination, citation_verifier, final_verdict):
        graph.add_node(node.__name__, bind(node))
    graph.add_edge(START, "scope_clarify")
    graph.add_conditional_edges("scope_clarify", lambda s: s["need_clarification"],
                                {True: END, False: "cost_router"})
    graph.add_conditional_edges("cost_router", lambda s: s["resolved_mode"],
                                {"simple": "quick_advisor", "deep": "supervisor_round1"})
    graph.add_edge("quick_advisor", "citation_verifier")
    graph.add_edge("supervisor_round1", "supervisor_review")
    graph.add_conditional_edges("supervisor_review", needs_exam,
                                {True: "cross_examination", False: "citation_verifier"})
    graph.add_edge("cross_examination", "citation_verifier")
    graph.add_edge("citation_verifier", "final_verdict")
    graph.add_edge("final_verdict", END)
    return graph.compile()


async def run_tribunal(question: str, *, runtime: TribunalRuntime,
                       pipeline_mode: Literal["auto", "simple", "deep"] = "auto",
                       clarification_reply: str | None = None, run_id: str | None = None,
                       enabled_skills: list[str] | None = None,
                       use_rag: bool = True, use_mcp: bool = True, use_web: bool = True,
                       max_concurrent: int | None = None, max_rounds: int | None = None) -> dict:
    state = TribunalState(question=question, clarification_reply=clarification_reply,
                          pipeline_mode=pipeline_mode, enabled_skills=enabled_skills or [],
                          use_rag=use_rag, use_mcp=use_mcp, use_web=use_web)
    if run_id:
        state["run_id"] = run_id
    if max_concurrent is not None:
        state["max_concurrent"] = max_concurrent
    if max_rounds is not None:
        state["max_rounds"] = max_rounds
    graph = build_tribunal_graph(runtime)
    try:
        result = await graph.ainvoke(state, output_keys=[*TribunalState.__annotations__, "_session"])
    except Exception as exc:
        if isinstance(exc.__cause__, asyncio.CancelledError):
            raise exc.__cause__
        raise
    session = result.pop("_session")
    result.update(event_count=session.events.seq, total_tokens=session.events.total_tokens.copy(),
                  duration_sec=round(perf_counter() - session.started, 3))
    return result
