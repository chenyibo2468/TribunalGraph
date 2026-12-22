import asyncio
import inspect

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from ..llm.client import extract_token_usage
from .prompts import (ADVOCATE_SYSTEM_PROMPT, AUDITOR_SYSTEM_PROMPT, COMPRESS_PROMPT,
                      QUICK_ADVISOR_SYSTEM_PROMPT, RED_TEAM_SYSTEM_PROMPT)
from .runtime import Session
from .state import SpecialistState
from .tools import execute_tool, role_tools

PROMPTS = {"advocate": ADVOCATE_SYSTEM_PROMPT, "red_team": RED_TEAM_SYSTEM_PROMPT,
           "auditor": AUDITOR_SYSTEM_PROMPT, "quick_advisor": QUICK_ADVISOR_SYSTEM_PROMPT}


async def _invoke(model, messages):
    method = getattr(model, "ainvoke", None) or getattr(model, "invoke", model)
    value = (method(messages) if inspect.iscoroutinefunction(method)
             else await asyncio.to_thread(method, messages))
    if inspect.isawaitable(value):
        value = await value
    if isinstance(value, str):
        return AIMessage(content=value)
    if isinstance(value, dict):
        return AIMessage(**value)
    return value


def build_specialist_graph(session: Session):
    runtime, events = session.runtime, session.events

    async def llm_call(state: SpecialistState):
        role = state["role"]
        history = state["messages"]
        budget = state.get("max_tool_calls", runtime.settings.max_tool_calls_per_agent)
        if not history:
            await events.emit("agent_started", role, "开始独立取证", role,
                              dict(role=role, task=state["task_prompt"], max_tool_calls=budget))
            initial = [session.system(role, PROMPTS[role]), HumanMessage(content=state["task_prompt"])]
        else:
            initial = []
        model = runtime.model
        if budget and hasattr(model, "bind_tools"):
            model = model.bind_tools(list(role_tools(session, role).values()))
        reply = await _invoke(model, history + initial)
        calls = getattr(reply, "tool_calls", [])
        await events.emit("agent_thought", role, "取证进展", f"{role} · 请求 {len(calls)} 次工具调用",
                          dict(tools=[c["name"] for c in calls]), extract_token_usage(reply))
        return dict(messages=[*initial, reply], max_tool_calls=budget)

    async def tool_node(state: SpecialistState):
        messages, items, errors = [], [], []
        count = state.get("tool_call_count", 0)
        for call in state["messages"][-1].tool_calls:
            # Every tool_call_id needs a response, including skipped batch entries.
            if count >= state["max_tool_calls"]:
                content = "工具预算已耗尽，本次请求未执行，不得作为证据。"
            else:
                count += 1
                content, evidence, failures = await execute_tool(
                    session, state["role"], call["name"], call["args"])
                items.extend(evidence)
                errors.extend(failures)
            messages.append(ToolMessage(content=content, tool_call_id=call["id"], name=call["name"]))
        return dict(messages=messages, tool_call_count=count, evidence_items=items, errors=errors)

    async def compress_notes(state: SpecialistState):
        messages = state["messages"] + [HumanMessage(content=COMPRESS_PROMPT)]
        reply = await _invoke(runtime.fast, messages)
        brief = str(reply.content).strip()
        if not brief:
            raise ValueError("未生成有效的压缩笔记")
        await events.emit("agent_compressed", state["role"], "取证笔记", brief[:160],
                          dict(brief=brief, tool_call_count=state.get("tool_call_count", 0)),
                          extract_token_usage(reply))
        return {"compressed_brief": brief}

    graph = StateGraph(SpecialistState)
    graph.add_node("llm_call", llm_call)
    graph.add_node("tool_node", tool_node)
    graph.add_node("compress_notes", compress_notes)
    graph.add_edge(START, "llm_call")
    graph.add_conditional_edges("llm_call", lambda s: bool(getattr(s["messages"][-1], "tool_calls", [])),
                                {True: "tool_node", False: "compress_notes"})
    graph.add_conditional_edges("tool_node", lambda s: s["tool_call_count"] < s["max_tool_calls"],
                                {True: "llm_call", False: "compress_notes"})
    graph.add_edge("compress_notes", END)
    return graph.compile()
