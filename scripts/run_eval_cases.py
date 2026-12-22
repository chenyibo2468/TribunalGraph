"""Run the acceptance cases against the real graph and export Markdown evidence."""

import argparse
import asyncio
import json
import os
import sys
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from langchain_core.messages import AIMessage, ToolMessage
from langsmith import tracing_context

from tribunal_graph.agents import TribunalRuntime, run_tribunal
from tribunal_graph.agents.prompts import COMPRESS_PROMPT
from tribunal_graph.agents.specialist import PROMPTS
from tribunal_graph.config import ROOT, Settings, get_today_str
from tribunal_graph.llm.client import create_chat_model
from tribunal_graph.mcp_server.client import DecisionCalcMCPClient
from tribunal_graph.rag.hybrid_retriever import HybridRetriever
from tribunal_graph.skills_loader.loader import SkillLoader


@dataclass(frozen=True)
class Case:
    question: str
    document: str
    queries: dict[str, str]
    passage: str
    conclusion: str
    flips: tuple[str, ...]
    mode: str = "deep"
    audit: str = ""
    inputs: dict | None = None
    challenge: str = ""


CASES = {
    "case1_offer_deep": Case(
        "查阅 Offer 档案，在两年储蓄至少18万元、周工时不超过52小时的约束下，"
        "北京大厂和杭州创业公司选哪家？用加权矩阵验算，储蓄和工时达标各占一半，达标10分，否则0分。",
        "01_career_offer_comparison.md",
        dict(advocate="杭州创业公司核心工程师 周均约50小时", red_team="北京大厂大促周末值班周均工时"),
        "周均约 50 小时", "按两项达标分优先考虑杭州，签约前确认发布期工时。",
        ("杭州周均超过52小时则暂停签约", "两年储蓄低于18万元则重选", "北京工时降至52小时以内则复评"),
        audit="weighted_decision_matrix",
        inputs=dict(criteria=[dict(name="储蓄", weight=1), dict(name="工时", weight=1)],
                    options=[dict(name="北京", scores={"储蓄": 10, "工时": 0}),
                             dict(name="杭州", scores={"储蓄": 10, "工时": 10})]),
    ),
    "case2_startup_deep": Case(
        "查阅智剪多智能体 SaaS 计划书，用 timeline_budget_audit 审计四项任务串行成本与工期。"
        "3人团队能否在35000元、16周内上线并获得500名付费用户？是否立项？",
        "02_ai_agent_startup_prd.md",
        dict(advocate="智剪多智能体 SaaS 团队乐观财务与增长假设 串行", red_team="智剪团队现状 预算 MVP"),
        "总预算 42,000 元", "暂缓原方案，先缩减范围并验证付费转化。",
        ("预算压至35000元以内再审", "关键路径缩至16周以内再审", "试点付费转化达到5%再评估增长假设"),
        audit="timeline_budget_audit",
        inputs=dict(max_budget=35000, max_weeks=16, tasks=[
            dict(name="脚本与检索", budget=4000, weeks=5),
            dict(name="渲染管线", budget=14000, weeks=7),
            dict(name="前端与上线", budget=9000, weeks=6),
            dict(name="推广", budget=15000, weeks=4),
        ]),
    ),
    "case3_research_deep": Case(
        "查阅毕业课题备忘录，单卡24GB、经费3000元、36周送审，选微调70B还是轻量多智能体事实验证？"
        "请交叉质证算力可行性与论文创新性。",
        "03_cuc_grad_research_options.md",
        dict(advocate="轻量级多智能体对抗式事实验证框架", red_team="微调70B多模态大模型显存溢出",
             auditor="研究者资源与硬性截止时间"),
        "全量 300 条样本", "优先轻量框架，用同一批样本做消融对照。",
        ("获得连续100小时的8卡资助则复评微调", "API费用超过3000元则缩减实验", "8周无基线则调整选题"),
        challenge="若对抗编排未优于单智能体，如何证明论文贡献？",
    ),
    "case4_quick_simple": Case(
        "只查智剪计划书，500名付费用户对应的月营收能否直接当成毛利润？",
        "02_ai_agent_startup_prd.md", dict(quick_advisor="智剪付费转化率 月营收 毛利率"),
        "月营收 49,500 元", "不能直接等同，计算毛利润还需扣除相应成本。",
        ("若相关成本为0，两者金额才相同",), mode="simple",
    ),
}


class FakeLLM:
    """Script only model decisions. ReAct executes the requested tools itself."""

    def __init__(self, case: Case):
        self.case = case

    async def ainvoke(self, messages):
        if messages[-1].content == COMPRESS_PROMPT or isinstance(messages[-1], ToolMessage):
            notes = [m.content[:240] for m in messages if isinstance(m, ToolMessage)]
            return AIMessage(content="\n".join(notes) or messages[-2].content)
        if "第二轮定向质证" in messages[1].content:
            return AIMessage(content="通过同样本消融检验增益，未获增益则撤回优势主张。")
        role = next(r for r, prompt in PROMPTS.items() if prompt.split("{skill_instructions}")[-1]
                    in messages[0].content)
        case = self.case
        if role == "auditor" and case.audit:
            name, args = case.audit, case.inputs
        else:
            name, args = "rag_search", dict(query=case.queries[role], top_k=1)
        return AIMessage(content="", tool_calls=[dict(name=name, args=args, id=f"call-{role}")])

    def with_structured_output(self, schema, method):
        async def respond(messages):
            case = self.case
            data = json.loads(messages[-1].content)
            if schema.__name__ == "ScopeDecision":
                return dict(need_clarification=False, case_brief=data["question"])
            if schema.__name__ == "SupervisorReview":
                disputes = [dict(topic="论文贡献", attacker="red_team", defender="advocate",
                                 challenge=case.challenge)] if case.challenge else []
                return dict(need_cross_examination=bool(disputes), disputes=disputes)
            if schema.__name__ == "VerificationSummary":
                items = data["evidence_items"]
                checks = []
                for source, phrase in [("rag", case.passage), ("mcp", case.audit)]:
                    if not phrase:
                        continue
                    match = next((i for i in items if i["source_type"] == source and
                                  (phrase in i["snippet"] if source == "rag" else phrase == i["ref"])), None)
                    checks.append(dict(claim=phrase if source == "rag" else f"取得 {phrase} 计算凭证",
                                       status="verified" if match else "unverified",
                                       evidence_ref=match["ref"] if match else ""))
                n = sum(c["status"] == "verified" for c in checks)
                return dict(total_claims=len(checks), verified=n, unverified=len(checks)-n,
                            disputed=0, checks=checks)
            if schema.__name__ == "Verdict":
                missing = data["verification_summary"]["unverified"]
                verdict = "证据不足，暂停判断。" if missing else case.conclusion
                return dict(verdict_markdown="离线预设裁决：" + verdict, confidence=0,
                            flip_conditions=list(case.flips))
            raise ValueError(schema.__name__)
        return respond


def assess(case, state, files, skills, offline):
    if state.get("need_clarification"):
        return "失败", [state["clarification_question"]]
    if not state.get("final_verdict") or not state.get("verification_summary"):
        return "失败", ["未完成核验和裁决"]
    issues = []
    if state.get("resolved_mode") != case.mode:
        issues.append("实际路由偏离预期")
    if case.mode == "simple" and (not state.get("quick_advisor_brief") or state.get("round_index")):
        issues.append("未走快速单兵路径")
    items = state["evidence_items"]
    if not any(i["source_type"] == "rag" and files.get(i["ref"].split("#")[0]) == case.document
               for i in items):
        issues.append(f"未命中 {case.document}")
    if case.audit and not any(i["source_type"] == "mcp" and i["ref"] == case.audit for i in items):
        issues.append(f"缺少 {case.audit} 计算凭证")
    if case.challenge and not state.get("cross_exam_notes"):
        issues.append("未取得交叉质证记录")
    checks = state["verification_summary"]
    if not checks["verified"]:
        issues.append("无已核验声明")
    elif offline and checks["unverified"]:
        issues.append("离线核验未匹配全部预期证据")
    if len(skills) < 4:
        issues.append("载入的角色规范不足四项")
    for error in state["errors"]:
        issues.append(f"{error['node']} {error.get('tool', '')} {error['error_type']}")
    return ("降级" if issues else "通过"), issues


@dataclass
class Result:
    case_id: str
    state: dict
    seconds: float
    status: str
    issues: list[str]
    skills: list[str]
    cross: bool


async def evaluate(case_ids, settings, offline, web):
    loader = SkillLoader()
    retriever = HybridRetriever(ROOT / "data" / "corpus")
    files = {d["doc_id"]: Path(d["source_path"]).name for d in retriever.list_documents()}
    results = []
    for case_id in case_ids:
        case = CASES[case_id]
        start = perf_counter()
        state, skills, events = {}, [], []

        def observe(event):
            events.append(event.type)
            if event.type == "skill_loaded":
                skills.append(event.detail["skill_id"])

        try:
            async with DecisionCalcMCPClient() as client:
                runtime = TribunalRuntime(
                    settings=settings, model=FakeLLM(case) if offline else create_chat_model(settings),
                    fast_model=None if offline else create_chat_model(settings, fast=True),
                    structured_mode=settings.llm_structured_mode, mcp_client=client,
                    retriever=retriever, skill_loader=loader, event_callback=observe)
                state = await run_tribunal(
                    case.question, runtime=runtime, pipeline_mode=case.mode, use_web=web,
                    enabled_skills=[s.id for s in loader.list_skills()])
            status, issues = assess(case, state, files, skills, offline)
        except Exception as exc:
            # Provider exceptions can include credentials or raw requests.
            stage = events[-1] if events else "初始化"
            status, issues = "失败", [f"{type(exc).__name__}（最后事件：{stage}）"]
        results.append(Result(case_id, state, perf_counter() - start, status, issues, skills,
                              "cross_exam_started" in events))
    return results, files


def render(results, files, mode, model, seconds, web):
    label = "离线回归模式（FakeLLM + 真实 RAG/MCP/Skills）" if mode == "offline" else "真实模型模式"
    lines = ["# TribunalGraph 评测报告", "", f"> **{label}**", "",
             f"模式：{mode} · 日期：{get_today_str()} · 模型：{model} · 总耗时：{seconds:.2f} s"
             f" · 公网检索：{'开启' if web else '关闭'}", ""]
    if mode == "offline":
        lines += ["离线裁决与翻转条件为预设文本。核验只检查原文片段与工具凭证，"
                  "不评判推理质量。FakeLLM 不产生计费 Token。", ""]
    lines += ["## 汇总表", "",
              "| 用例 ID | 请求 → 实际路由 | 状态 | 耗时(s) | Token 输入 / 输出 | RAG / MCP | "
              "核验 verified / total_claims | 交叉质证 | 翻转条件数 | 隔离错误数 |",
              "|---|---|---|---:|---:|---:|---:|---|---:|---:|"]
    for r in results:
        s = r.state
        counts = [i["source_type"] for i in s.get("evidence_items", [])]
        usage = s.get("total_tokens", {})
        checks = s.get("verification_summary", {})
        lines.append(
            f"| {r.case_id} | {CASES[r.case_id].mode} → {s.get('resolved_mode', '—')} | {r.status} | "
            f"{r.seconds:.2f} | {usage.get('input', '—')} / {usage.get('output', '—')} | "
            f"{counts.count('rag')} / {counts.count('mcp')} | "
            f"{checks.get('verified', '—')} / {checks.get('total_claims', '—')} | "
            f"{'是' if r.cross else '否'} | {len(s.get('flip_conditions', []))} | {len(s.get('errors', []))} |")
    lines += ["", "## 分用例详单"]
    for r in results:
        s = r.state
        lines += ["", f"### {r.case_id} · {r.status}", "", CASES[r.case_id].question, "",
                  f"- 路由理由（route_reason）：{s.get('route_reason') or '未路由'}",
                  f"- 已加载 Skills：{', '.join(r.skills) or '无'}",
                  f"- 翻转条件（flip_conditions）：{'；'.join(s.get('flip_conditions', [])) or '无'}"]
        if r.issues:
            lines.append("- 异常或缺口：" + "；".join(r.issues))
        for note in s.get("cross_exam_notes", []):
            lines.append("- 质证回应：" + " ".join(note.split())[:180])
        lines += ["", "**证据来源（前 5 条）**", ""]
        items = s.get("evidence_items", [])
        for n, item in enumerate(items[:5], 1):
            kind, ref = item["source_type"], item["ref"]
            title = files.get(ref.split("#")[0], item["title"]) if kind == "rag" else item["title"]
            snippet = " ".join(item["snippet"].split())
            lines.append(f"{n}. {kind.upper()} `{ref}` · {title} — {snippet[:320 if kind == 'mcp' else 90]}")
        if not items:
            lines.append("无证据记录。")
        summary = " ".join(s.get("final_verdict", "").split())[:300]
        lines += ["", f"**最终裁决摘要**　{summary or '未生成裁决。'}"]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="TribunalGraph 代表性用例评测")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument("--output", type=Path, help="Markdown 报告路径")
    parser.add_argument("--no-web", action="store_true", help="关闭公网检索（离线模式始终关闭）")
    args = parser.parse_args()
    offline = args.mode == "offline"
    web = not offline and not args.no_web
    settings = (Settings(_env_file=None, llm_api_key="", deepseek_api_key="", openai_api_key="",
                         llm_structured_mode="auto", max_concurrent_agents=3,
                         max_debate_rounds=2, max_tool_calls_per_agent=4) if offline else Settings())
    if not offline and settings.llm_api_key in ("", "your_deepseek_api_key_here"):
        print("live 模式需要在 .env 或环境变量中配置有效的 LLM_API_KEY、"
              "DEEPSEEK_API_KEY 或 OPENAI_API_KEY。", file=sys.stderr)
        return 2

    start = perf_counter()
    # The Judge always records its decision. Keep regression runs out of the user's ledger.
    tracing = tracing_context(enabled=False) if offline else nullcontext()
    with TemporaryDirectory() as temp, tracing:
        old_db = os.environ.get("VERDICT_LEDGER_DB")
        os.environ["VERDICT_LEDGER_DB"] = str(Path(temp) / "eval.db")
        try:
            results, files = asyncio.run(evaluate(args.cases, settings, offline, web))
        finally:
            if old_db is None:
                os.environ.pop("VERDICT_LEDGER_DB")
            else:
                os.environ["VERDICT_LEDGER_DB"] = old_db
    seconds = perf_counter() - start
    model = "FakeLLM" if offline else settings.llm_model
    output = args.output or ROOT / "data" / "eval_reports" / f"eval_summary_{args.mode}.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(results, files, args.mode, model, seconds, web), encoding="utf-8")
    for result in results:
        print(f"{result.case_id} {result.status} {result.seconds:.2f}s")
    print(f"报告：{output} （总耗时 {seconds:.2f}s）")
    return int(any(r.status == "失败" for r in results))


if __name__ == "__main__":
    sys.exit(main())
