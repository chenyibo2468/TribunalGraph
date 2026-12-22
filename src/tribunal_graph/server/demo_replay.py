"""Fixed offline example. No model, tool, network or ledger access during playback."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from time import perf_counter

from ..schemas import EvidenceItem, TribunalEvent

_SKILLS = {
    "evidence-triangulation": ("三角信源互证与防幻觉纪律", ["advocate", "red_team", "quick_advisor"],
                               "先查私有档案，区分事实、推演与待核实假设。"),
    "premortem-redteam": ("红队事前验尸纪律", ["red_team"], "倒推失败路径，核查乐观假设。"),
    "quantitative-rigor": ("定量审计与禁止心算纪律", ["auditor"], "优先审计硬约束与翻转阈值。"),
    "verdict-precision": ("首席裁决与翻转条件撰写纪律", ["judge"], "明确裁决与可执行的翻转条件。"),
}
_CASE = "智剪 SaaS 能否在 16 周、35,000 元内上线并获取 500 名付费用户？"
_SNIPPET = "四项任务各需 5、7、6、4 周，预算分别为 4,000、14,000、9,000、15,000 元。"
_RAG = "rag_search"
_AUDIT = "timeline_budget_audit"
_SIM = "monte_carlo_sensitivity"
_FOCUS = {"advocate": "核对产品收益与首批付费目标", "red_team": "审查转化率与交付假设",
          "auditor": "核算串行工期和资金缺口"}


def _steps(mode, enabled_skills):
    simple = mode == "simple"
    selected = set(_SKILLS if enabled_skills is None else enabled_skills)
    for key, (name, roles, preview) in _SKILLS.items():
        if key in selected:
            yield "skill_loaded", "system", "载入演示规范", name, dict(
                skill_id=key, name=name, path=f"skills/{key}/SKILL.md",
                target_roles=roles.copy(), content_preview=preview)

    yield "tool_registered", "system", "本地档案", "智剪立项计划书", dict(
        source="rag", tools=[dict(name=_RAG, description="检索私有档案片段")])
    if not simple:
        yield "tool_registered", "system", "定量工具", "预算审计与敏感性分析", dict(
            source="mcp", tools=[dict(name=_AUDIT, description="核查串行工期与预算上限"),
                                 dict(name=_SIM, description="采样估算节支对预算的影响")])
    yield "scope_clarification", "scope", "案情确认", _CASE, dict(
        need_clarification=False, clarification_question="", case_brief=_CASE)
    reason = "单兵快速核对计划书" if simple else "工期与预算同时受限，需要三方交叉核查"
    yield "route_decision", "router", "演示路径", reason, dict(
        requested_mode=mode, resolved_mode="simple" if simple else "deep", confidence=1.0, reason=reason)

    rag = (_RAG, {"query": "智剪 研发周期 预算", "top_k": 1},
            {"chunk_id": "doc02#c02", "snippet": _SNIPPET})
    evidence = [EvidenceItem(evidence_id="demo-1", source_type="rag", ref="doc02#c02",
                             title="智剪 SaaS 立项计划书 · 研发周期", snippet=_SNIPPET, score=1.0)]
    if simple:
        yield from _agent("quick_advisor", "快速核对资源上限", [rag],
                          "计划书列出的串行总工期为 22 周，预算为 42,000 元，均超限。")
    else:
        tasks = [dict(agent=role, focus=focus) for role, focus in _FOCUS.items()]
        yield "supervisor_dispatch", "supervisor", "首轮派发", "三方独立取证", dict(round=1, tasks=tasks)
        yield from _agent("advocate", _FOCUS["advocate"], [rag],
                          "先推出脚本和字幕功能，可用小规模试点验证付费意愿。")
        yield from _agent("red_team", _FOCUS["red_team"], [rag],
                          "首月 10,000 名注册用户及 5% 付费转化率均属假设。")
        audit = (_AUDIT, dict(max_budget=35000, max_weeks=16, tasks=[
            dict(name="脚本引擎", weeks=5, budget=4000), dict(name="云端渲染", weeks=7, budget=14000),
            dict(name="前端上线", weeks=6, budget=9000), dict(name="推广测试", weeks=4, budget=15000)]),
            dict(total_weeks=22, total_budget=42000, is_feasible=False, week_utilization=1.375,
                 budget_utilization=1.2, conflicts=["预算超限：42000 > 35000", "工期超限：22 > 16"]))
        # Fixed-seed snapshot of the local calculator. A = cap, B = cost after savings.
        sim = (_SIM, dict(base_option_a=35000, base_option_b=42000, iterations=2000, seed=42,
                          factors=[dict(name="节支额", impact_a_min=0, impact_a_max=0,
                                        impact_b_min=-14000, impact_b_max=0)]),
               dict(option_a_win_rate=0.487, option_b_win_rate=0.513, tie_rate=0.0,
                    delta_p10=-5572.27, delta_p50=-123.39, delta_p90=5537.15,
                    top_flip_factors=[dict(name="节支额", flip_threshold=7000, sensitivity=1.0,
                                           reachable=True)]))
        yield from _agent("auditor", _FOCUS["auditor"], [audit, sim],
                          "超出 6 周和 7,000 元。假设均匀节支 0 至 14,000 元，48.7% 的样本低于预算。")
        for number, (tool, _, result) in enumerate([audit, sim], 2):
            evidence.append(EvidenceItem(evidence_id=f"demo-{number}", source_type="mcp", ref=tool,
                                         title=tool, snippet=json.dumps(result, ensure_ascii=False), score=1.0))

        challenge = "并行开发能解决 7,000 元的资金缺口吗？"
        yield "cross_exam_started", "cross_exam", "交叉质证", challenge, dict(disputes=[
            dict(topic="并行开发与预算", attacker="red_team", defender="advocate", challenge=challenge)])
        yield from _agent("advocate", challenge, [],
                          "并行只能缩短工期。建议暂缓云端渲染，重新报价后再审。", round_index=2)

    checks = [
        dict(claim="串行共 22 周，预算 42,000 元", status="verified",
             evidence_ref="doc02#c02" if simple else _AUDIT, note="两项均超过立项上限。"),
        dict(claim="原方案能在 16 周内上线", status="disputed", evidence_ref="doc02#c02",
             note="串行计划超期，尚无可行的并行排期。"),
        dict(claim="首月付费转化率达到 5%", status="unverified", evidence_ref="",
             note="缺少试点转化数据。"),
    ]
    yield "claim_verified", "verifier", "声明核验", "已证实、存疑、未证实各一项", dict(
        total_claims=len(checks), verified=1, disputed=1, unverified=1, checks=checks)

    flips = ["总预算降至 35,000 元以内", "交付排期缩短至 16 周以内", "试点付费转化率达到 5%"]
    sources = "[1] 智剪 SaaS 立项计划书 · doc02#c02"
    audit_note = "按计划书串行估算，工期超出 6 周，预算超出 7,000 元 [1]。"
    if not simple:
        audit_note = ("审计确认超出 6 周和 7,000 元 [2]。假设节支额在 0 至 14,000 元间均匀分布，"
                      "2,000 次采样中仅 48.7% 低于预算上限 [3]。并行开发不能填补资金缺口。")
        sources += f"\n\n[2] {_AUDIT}\n\n[3] {_SIM}（种子 42）"
    conditions = "\n".join(f"- {item}" for item in flips)
    markdown = f"""## 一、最终裁决与置信度
演示回放模式 · 暂缓智剪 SaaS 原方案，建议先做小规模试点。示例置信度 85%。

## 二、核心分歧与核验
| 目标 | 核验意见 |
| --- | --- |
| 16 周内上线 | 串行计划需 22 周 [1]，并行排期尚待验证 |
| 获得 500 名付费用户 | 5% 转化率缺乏试点数据 |

## 三、定量审计与翻转条件
{audit_note}

以下条件全部满足后，改为建议立项。

{conditions}

## 四、分阶段执行建议与来源清单
先试用脚本和字幕功能，记录实际付费率。再核定渲染成本与排期，提交复审。

{sources}"""
    yield "verdict_complete", "judge", "演示回放完成", "暂缓原方案，先试点再复审", dict(
        verdict_markdown=markdown, flip_conditions=flips, evidence_items=[e.model_dump() for e in evidence],
        total_tokens={"input": 0, "output": 0})


def _agent(role, focus, calls, brief, round_index=1):
    node = "advocate" if role == "quick_advisor" else role
    info = {"role": role, "round": round_index}
    yield "agent_started", node, "开始取证" if calls else "开始回应", focus, dict(**info, task=focus)
    yield "agent_thought", node, "核查重点", focus, dict(**info, tools=[c[0] for c in calls])
    for name, args, result in calls:
        tool = dict(**info, tool=name, args=args, source="rag" if name == _RAG else "mcp")
        yield "tool_start", node, "演示工具调用", name, tool
        yield "tool_end", node, "演示工具结果", name, dict(**tool, result=result, ok=True, duration_ms=0)
    yield "agent_compressed", node, "取证笔记" if calls else "质证回应", brief, dict(
        **info, brief=brief, tool_call_count=len(calls))


async def stream_demo_replay(
    run_id: str, question: str, *, pipeline_mode: str = "deep",
    enabled_skills: list[str] | None = None, step_delay: float = 0.12,
) -> AsyncIterator[TribunalEvent]:
    started = perf_counter()
    if step_delay > 0:
        await asyncio.sleep(step_delay)
    yield TribunalEvent(
        run_id=run_id, seq=1, timestamp=datetime.now(timezone.utc), type="session_started",
        node="system", title="演示回放模式", summary="离线演示回放 · 智剪 SaaS 固定案例",
        detail=dict(demo_mode=True, question=question, pipeline_mode=pipeline_mode),
    )
    for seq, (kind, node, title, summary, detail) in enumerate(_steps(pipeline_mode, enabled_skills), 2):
        if step_delay > 0:
            await asyncio.sleep(step_delay)
        if kind == "verdict_complete":
            detail["duration_sec"] = round(perf_counter() - started, 3)
        yield TribunalEvent(run_id=run_id, seq=seq, timestamp=datetime.now(timezone.utc),
                            type=kind, node=node, title=title, summary=summary, detail=detail)
