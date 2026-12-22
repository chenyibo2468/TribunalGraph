import operator
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import BaseMessage


class TribunalState(TypedDict, total=False):
    run_id: str
    question: str
    clarification_reply: str | None
    pipeline_mode: Literal["auto", "simple", "deep"]
    resolved_mode: Literal["simple", "deep"]
    route_reason: str
    route_confidence: float
    need_clarification: bool
    clarification_question: str
    case_brief: str
    enabled_skills: list[str]
    use_rag: bool
    use_mcp: bool
    use_web: bool
    max_concurrent: int
    max_rounds: int
    round_index: int
    advocate_brief: str
    red_team_brief: str
    auditor_brief: str
    quick_advisor_brief: str
    cross_exam_notes: Annotated[list[str], operator.add]
    evidence_items: Annotated[list[dict], operator.add]
    errors: Annotated[list[dict], operator.add]
    disputes: list[dict]
    verification_summary: dict
    final_verdict: str
    flip_conditions: list[str]
    verdict_confidence: float


class SpecialistState(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], operator.add]
    role: str
    task_prompt: str
    tool_call_count: int
    max_tool_calls: int
    compressed_brief: str
    evidence_items: Annotated[list[dict], operator.add]
    errors: Annotated[list[dict], operator.add]
