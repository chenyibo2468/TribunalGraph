import asyncio

from ..config import get_today_str
from ..schemas import SupervisorReview
from .prompts import CROSS_EXAM_USER_TEMPLATE, SUPERVISOR_REVIEW_SYSTEM_PROMPT
from .runtime import Session
from .specialist import build_specialist_graph
from .state import TribunalState

FOCUS = {"advocate": "主张最优方案，核实收益与可行性",
         "red_team": "反证乐观假设，倒推失败路径",
         "auditor": "核对硬约束并定量验算"}


async def _dispatch(state, session, tasks, *, cross=False):
    semaphore = asyncio.Semaphore(state["max_concurrent"])
    specialist = build_specialist_graph(session)
    budget = session.runtime.settings.max_tool_calls_per_agent
    completed = {}

    async def run(role, prompt):
        async with semaphore:
            initial = dict(role=role, task_prompt=prompt, tool_call_count=0, max_tool_calls=budget)
            # Keep completed tool results even if a later model call fails.
            async for snapshot in specialist.astream(
                initial, config={"recursion_limit": 2 * budget + 5}, stream_mode="values"
            ):
                completed[role] = snapshot
            return completed[role]["compressed_brief"]

    results = await asyncio.gather(*(run(role, prompt) for role, prompt in tasks.items()),
                                   return_exceptions=True)
    update = dict(evidence_items=[], errors=[], cross_exam_notes=[])
    for role, result in zip(tasks, results):
        partial = completed.get(role, {})
        update["evidence_items"].extend(partial.get("evidence_items", []))
        update["errors"].extend(partial.get("errors", []))
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, Exception):
            # LangGraph can wrap node-originated cancellation as NodeCancelledError.
            if isinstance(result.__cause__, asyncio.CancelledError):
                raise result.__cause__
            update["errors"].append(await session.events.warning(role, result, role=role))
            brief = f"[角色执行异常，已降级隔离：{type(result).__name__}]"
        else:
            brief = result
        if cross:
            update["cross_exam_notes"].append(f"{role}：{brief}")
        else:
            update[f"{role}_brief"] = brief
    return update


async def quick_advisor(state: TribunalState, session: Session):
    return await _dispatch(state, session, {"quick_advisor": state["case_brief"]})


async def supervisor_round1(state: TribunalState, session: Session):
    detail = dict(round=1, tasks=[dict(agent=k, focus=v) for k, v in FOCUS.items()])
    await session.events.emit("supervisor_dispatch", "supervisor", "首轮派发",
                              "正方、红队、审计员独立取证", detail)
    tasks = {role: f"{state['case_brief']}\n任务：{focus}" for role, focus in FOCUS.items()}
    return dict(round_index=1, **await _dispatch(state, session, tasks))


async def supervisor_review(state: TribunalState, session: Session):
    briefs = {role: state[f"{role}_brief"] for role in FOCUS}
    review = await session.structured("supervisor", SUPERVISOR_REVIEW_SYSTEM_PROMPT,
                                      SupervisorReview, dict(case_brief=state["case_brief"], **briefs))
    return review.model_dump()


async def cross_examination(state: TribunalState, session: Session):
    await session.events.emit("cross_exam_started", "cross_exam", "启动交叉质证",
                              f"复核 {len(state['disputes'])} 项分歧", {"disputes": state["disputes"]})
    challenges = {}
    for item in state["disputes"]:
        role = item["defender"]
        if role not in FOCUS:
            role = "red_team" if item["attacker"] == "advocate" else "advocate"
        prompt = f"{item['topic']} · {item['attacker']}：{item['challenge']}"
        challenges.setdefault(role, []).append(prompt)
    tasks = {role: CROSS_EXAM_USER_TEMPLATE.format(
        today=get_today_str(), skill_instructions="", case_brief=state["case_brief"],
        defender=role, brief=state[f"{role}_brief"], challenges="\n".join(lines))
        for role, lines in challenges.items()}
    return dict(round_index=state["round_index"] + 1,
                **await _dispatch(state, session, tasks, cross=True))
