from ..schemas import RouteDecision, ScopeDecision
from .prompts import ROUTER_SYSTEM_PROMPT, SCOPE_SYSTEM_PROMPT
from .runtime import Session
from .state import TribunalState


async def scope_clarify(state: TribunalState, session: Session):
    reply = (state.get("clarification_reply") or "").strip()
    question = state["question"]
    if reply:
        question += f"\n用户补充（不再追问）：{reply}"
    scope = await session.structured("scope", SCOPE_SYSTEM_PROMPT, ScopeDecision,
                                     {"question": question}, fast=True)
    need = scope.need_clarification and not reply
    brief = scope.case_brief.strip()
    if reply and (reply not in brief or state["question"] not in brief):
        brief = f"{question}\n{brief}".strip()
    followup = scope.clarification_question.strip() or "请补充决策目标与最重要的限制条件。"
    result = dict(need_clarification=need, clarification_question=followup if need else "",
                  case_brief=brief or question)
    await session.events.emit("scope_clarification", "scope", "案情确认",
                              followup if need else result["case_brief"][:160], result)
    return result


async def cost_router(state: TribunalState, session: Session):
    mode = state["pipeline_mode"]
    if mode in ("simple", "deep"):
        route = RouteDecision(resolved_mode=mode, confidence=1, reason="用户手动指定模式")
    else:
        route = await session.structured("router", ROUTER_SYSTEM_PROMPT, RouteDecision,
                                         {"case_brief": state["case_brief"]}, fast=True)
    await session.events.emit("route_decision", "router", "推演模式", route.reason,
                              dict(requested_mode=mode, **route.model_dump()))
    return dict(resolved_mode=route.resolved_mode, route_confidence=route.confidence,
                route_reason=route.reason)
