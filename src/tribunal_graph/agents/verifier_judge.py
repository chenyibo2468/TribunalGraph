from collections import Counter
from time import perf_counter

from pydantic import BaseModel, Field

from ..schemas import VerificationSummary
from .prompts import JUDGE_SYSTEM_PROMPT, VERIFIER_SYSTEM_PROMPT
from .runtime import Session
from .state import TribunalState
from .tools import LEDGER, execute_tool


class Verdict(BaseModel):
    verdict_markdown: str = Field(min_length=1)
    flip_conditions: list[str] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


def _record(state):
    keys = ("case_brief", "quick_advisor_brief", "advocate_brief", "red_team_brief",
            "auditor_brief", "disputes", "cross_exam_notes", "errors")
    return {k: state[k] for k in keys if k in state}


async def citation_verifier(state: TribunalState, session: Session):
    items = state["evidence_items"]
    summary = await session.structured("verifier", VERIFIER_SYSTEM_PROMPT, VerificationSummary,
                                       dict(**_record(state), evidence_items=items))
    # Normalize aliases before the judge deduplicates repeated hits.
    aliases = {i["evidence_id"]: i["ref"] for i in items}
    refs = set(aliases.values())
    for check in summary.checks:
        check.evidence_ref = aliases.get(check.evidence_ref, check.evidence_ref)
        if check.status == "verified" and (not check.evidence_ref or check.evidence_ref not in refs):
            check.status = "unverified"
            check.note = "引用未匹配本次取证记录。"
    counts = Counter(c.status for c in summary.checks)
    summary.total_claims = len(summary.checks)
    summary.verified = counts["verified"]
    summary.disputed = counts["disputed"]
    summary.unverified = counts["unverified"]
    await session.events.emit("claim_verified", "verifier", "声明核验",
                              f"{summary.total_claims} 项声明，{summary.verified} 项有据可查",
                              summary.model_dump())
    return {"verification_summary": summary.model_dump()}


def _number_sources(items):
    unique = {}
    for item in items:
        # Two audits using the same tool can legitimately reach different results.
        key = (item["source_type"], item["ref"],
               item["snippet"] if item["source_type"] == "mcp" else "")
        unique.setdefault(key, item)
    return [dict(number=n, **item) for n, item in enumerate(unique.values(), 1)]


async def final_verdict(state: TribunalState, session: Session):
    sources = _number_sources(state["evidence_items"])
    record = dict(**_record(state), evidence_items=sources,
                  verification_summary=state["verification_summary"])
    verdict = await session.structured("judge", JUDGE_SYSTEM_PROMPT, Verdict, record)
    errors = []
    if state["use_mcp"] and LEDGER in session.tools:
        args = dict(case_id=state["run_id"], question=state["question"],
                    verdict=verdict.verdict_markdown, confidence=verdict.confidence,
                    flip_condition="\n".join(verdict.flip_conditions))
        _, _, errors = await execute_tool(session, "judge", LEDGER, args)
    detail = dict(verdict_markdown=verdict.verdict_markdown, flip_conditions=verdict.flip_conditions,
                  evidence_items=sources, duration_sec=round(perf_counter() - session.started, 3),
                  total_tokens=session.events.total_tokens.copy())
    await session.events.emit("verdict_complete", "judge", "终审完成",
                              verdict.verdict_markdown[:160], detail)
    return dict(final_verdict=verdict.verdict_markdown, flip_conditions=verdict.flip_conditions,
                verdict_confidence=verdict.confidence, errors=errors)
