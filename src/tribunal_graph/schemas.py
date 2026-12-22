from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt


class ScopeDecision(BaseModel):
    need_clarification: bool
    clarification_question: str = ""
    verification: str = ""
    case_brief: str = ""


class RouteDecision(BaseModel):
    resolved_mode: Literal["simple", "deep"]
    confidence: float = Field(ge=0, le=1)
    reason: str


class DisputeItem(BaseModel):
    topic: str
    attacker: str
    defender: str
    challenge: str


class SupervisorReview(BaseModel):
    need_cross_examination: bool
    disputes: list[DisputeItem] = Field(default_factory=list)


class ClaimCheck(BaseModel):
    claim: str
    status: Literal["verified", "disputed", "unverified"]
    evidence_ref: str = ""
    note: str = ""


class VerificationSummary(BaseModel):
    total_claims: NonNegativeInt
    verified: NonNegativeInt
    disputed: NonNegativeInt
    unverified: NonNegativeInt
    checks: list[ClaimCheck]


class EvidenceItem(BaseModel):
    evidence_id: str
    source_type: Literal["rag", "mcp", "web"]
    title: str
    ref: str
    snippet: str
    score: float


class RagHit(BaseModel):
    doc_id: str
    title: str
    section: str
    chunk_id: str
    source_path: str
    bm25_score: float
    vec_score: float
    rrf_score: float
    snippet: str


class SkillMetadata(BaseModel):
    id: str
    name: str
    description: str
    target_roles: list[str]
    path: str


class TokenUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: NonNegativeInt = 0
    output: NonNegativeInt = 0


class TribunalEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str
    seq: int = Field(ge=1)
    timestamp: datetime
    type: Literal[
        "session_started", "skill_loaded", "tool_registered", "scope_clarification",
        "route_decision", "supervisor_dispatch", "agent_started", "agent_thought",
        "tool_start", "tool_end", "agent_compressed", "cross_exam_started",
        "claim_verified", "verdict_complete", "warning", "error", "stopped",
    ]
    node: Literal["scope", "router", "supervisor", "advocate", "red_team", "auditor",
                  "cross_exam", "verifier", "judge", "system"]
    title: str
    summary: str
    detail: dict = Field(default_factory=dict)
    tokens: TokenUsage = Field(default_factory=TokenUsage)
