import asyncio
import inspect
import json
from time import perf_counter
from uuid import uuid4

from langchain_core.tools import StructuredTool, tool

from ..schemas import EvidenceItem
from ..tools.think import think_tool
from ..tools.web_search import web_search
from .runtime import Session
from .state import TribunalState

AUDIT_TOOLS = {"weighted_decision_matrix", "monte_carlo_sensitivity",
               "timeline_budget_audit", "query_verdict_ledger"}
LEDGER = "record_verdict_ledger"


def _evidence(source, ref, title, snippet, score=1.0):
    return EvidenceItem(evidence_id=uuid4().hex, source_type=source, title=title,
                        ref=ref, snippet=snippet, score=score).model_dump()


async def register_tools(session: Session, state: TribunalState):
    runtime = session.runtime
    errors = []

    @tool
    async def rag_search(query: str, top_k: int = 5):
        """从本地私有档案检索相关片段，返回来源编号与正文。"""
        hits = await asyncio.to_thread(runtime.retriever.search, query, top_k)
        return [_evidence("rag", h.chunk_id, f"{h.title} · {h.section}", h.snippet,
                          h.rrf_score) for h in hits]

    @tool
    async def web_search_tool(query: str, max_results: int = 4):
        """在公网检索公开资料，返回来源网址、标题与摘要。"""
        search = runtime.web_search_fn
        kwargs = dict(query=query, max_results=max_results)
        if search is web_search:
            kwargs["tavily_api_key"] = runtime.settings.tavily_api_key
        result = (search(**kwargs) if inspect.iscoroutinefunction(search)
                  else await asyncio.to_thread(search, **kwargs))
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, dict):
            if not result.get("ok", True):
                raise RuntimeError(result.get("error") or "公网检索失败")
            result = result["results"]
        if not result:
            raise RuntimeError("公网检索无结果")
        return [_evidence("web", r["url"], r["title"], r["snippet"]) for r in result]

    groups = {"builtin": [StructuredTool.from_function(think_tool)]}
    if state["use_rag"] and runtime.retriever is not None:
        groups["rag"] = [rag_search]
    if state["use_web"]:
        groups["web"] = [web_search_tool]
    if state["use_mcp"]:
        try:
            tools = runtime.mcp_tools
            if tools is None and runtime.mcp_client is not None:
                tools = await runtime.mcp_client.to_langchain_tools()
            groups["mcp"] = [t for t in tools or [] if t.name in AUDIT_TOOLS | {LEDGER}]
        except Exception as exc:
            errors.append(await session.events.warning("system", exc, source="mcp"))

    for source, tools in groups.items():
        if not tools:
            continue
        for t in tools:
            session.tools[t.name] = t
            session.sources[t.name] = source
        detail = dict(source=source, tools=[dict(name=t.name, description=t.description)
                                           for t in tools])
        await session.events.emit("tool_registered", "system", "工具就绪",
                                  f"{source} · {len(tools)} 个工具", detail)
    return errors


def role_tools(session: Session, role: str):
    return {name: t for name, t in session.tools.items()
            if session.sources[name] != "mcp" or (role == "auditor" and name in AUDIT_TOOLS)}


async def execute_tool(session: Session, role, name, args):
    """Check permissions on execution too, including calls invented by the model."""
    events = session.events
    params = {k: str(v)[:120] for k, v in args.items()}
    info = dict(tool=name, args=params, source=session.sources.get(name, "unknown"))
    await events.emit("tool_start", role, "调用工具", name, info)
    start = perf_counter()
    items, errors = [], []
    try:
        if role == "judge" and name == LEDGER:
            selected = session.tools[name]
        else:
            selected = role_tools(session, role)[name]
        result = await selected.ainvoke(args)
        if isinstance(result, dict) and result.get("ok") is False:
            raise RuntimeError(result.get("error") or f"{name} 执行失败")
        if info["source"] in ("web", "rag"):
            items = result
            content = "\n\n".join(f"[{i['ref']}] {i['title']}\n{i['snippet']}"
                                  for i in items) or "未找到相关档案。"
        elif info["source"] == "mcp":
            content = json.dumps(result, ensure_ascii=False)
            if name != LEDGER:
                items = [_evidence("mcp", name, selected.description or name, content[:2000])]
        else:
            content = str(result)
    except Exception as exc:
        error = await events.warning(role, exc, tool=name)
        errors.append(error)
        content = json.dumps(dict(ok=False, error=error, instruction="未取得证据，请披露失败"),
                             ensure_ascii=False)
    elapsed = round((perf_counter() - start) * 1000, 2)
    await events.emit("tool_end", role, "工具执行完成" if not errors else "工具执行失败",
                      name, dict(**info, duration_ms=elapsed, ok=not errors, preview=content[:300]))
    return content, items, errors
