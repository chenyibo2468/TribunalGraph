import math
import os
import random
import sqlite3
from contextlib import closing
from pathlib import Path
from statistics import quantiles

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, validate_call

from ..config import ROOT

mcp = FastMCP("decision-calc-mcp")


class Named(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)
    name: str = Field(min_length=1)


class Criterion(Named):
    weight: float = Field(ge=0)


class Option(Named):
    scores: dict[str, float]


class Factor(Named):
    impact_a_min: float
    impact_a_max: float
    impact_b_min: float
    impact_b_max: float


class Task(Named):
    budget: float = Field(ge=0)
    weeks: float = Field(ge=0)


def _unique(items):
    if not items or len({i.name for i in items}) != len(items):
        raise ValueError("列表不能为空，名称不可重复")


@mcp.tool()
@validate_call
def weighted_decision_matrix(options: list[Option], criteria: list[Criterion]) -> dict:
    """按非负权重汇总各方案 scores（维度名到 0–10 分的映射）。"""
    _unique(criteria)
    _unique(options)
    total = math.fsum(c.weight for c in criteria)
    if total <= 0 or len(options) < 2:
        raise ValueError("需要至少两个方案且权重之和必须为正")
    weights = {c.name: c.weight / total for c in criteria}
    ranking = []
    for opt in options:
        if opt.scores.keys() != weights.keys() or not all(0 <= s <= 10 for s in opt.scores.values()):
            raise ValueError("评分必须覆盖所有维度且在 0–10 之间")
        parts = {k: w * opt.scores[k] for k, w in weights.items()}
        ranking.append(dict(name=opt.name, score=math.fsum(parts.values()), contributions=parts))
    ranking.sort(key=lambda r: r["score"], reverse=True)
    return dict(normalized_weights=weights, ranking=ranking,
                margin=ranking[0]["score"] - ranking[1]["score"])


@mcp.tool()
@validate_call
def monte_carlo_sensitivity(base_option_a: FiniteFloat, base_option_b: FiniteFloat,
                            factors: list[Factor], iterations: int = 2000, seed: int = 42) -> dict:
    """独立均匀采样 A/B 增量。敏感度为将单因子替换为期望值后胜负改变的频率。"""
    _unique(factors)
    if not 2 <= iterations <= 1000000 or iterations * len(factors) > 5000000:
        raise ValueError("迭代次数应在 2–1000000，因子总采样数不超过 5000000")
    expected = []
    for f in factors:
        if f.impact_a_min > f.impact_a_max or f.impact_b_min > f.impact_b_max:
            raise ValueError("因子下限不能大于上限")
        expected.append((f.impact_a_min + f.impact_a_max - f.impact_b_min - f.impact_b_max) / 2)
    rng = random.Random(seed)
    base = base_option_a - base_option_b
    flips = [0] * len(factors)
    deltas = []

    def sign(x):
        return (x > 0) - (x < 0)

    for _ in range(iterations):
        impacts = [rng.uniform(f.impact_a_min, f.impact_a_max)
                   - rng.uniform(f.impact_b_min, f.impact_b_max) for f in factors]
        delta = base + math.fsum(impacts)
        deltas.append(delta)
        for i, value in enumerate(impacts):
            flips[i] += sign(delta) != sign(delta + (expected[i] - value))
    ranking = []
    for i, f in enumerate(factors):
        threshold = expected[i] - (base + math.fsum(expected))
        ranking.append(dict(name=f.name, sensitivity=flips[i] / iterations,
                            flip_threshold=threshold,
                            reachable=f.impact_a_min - f.impact_b_max <= threshold
                            <= f.impact_a_max - f.impact_b_min,
                            explanation=f"其他因子取均值，该因子 A−B 大于 {threshold:g} 时 A 胜，小于时 B 胜"))
    ranking.sort(key=lambda r: r["sensitivity"], reverse=True)
    p = quantiles(deltas, n=10, method="inclusive")
    return dict(option_a_win_rate=sum(d > 0 for d in deltas) / iterations,
                option_b_win_rate=sum(d < 0 for d in deltas) / iterations,
                tie_rate=deltas.count(0) / iterations, delta_p10=p[0], delta_p50=p[4],
                delta_p90=p[8], top_flip_factors=ranking)


@mcp.tool()
@validate_call
def timeline_budget_audit(tasks: list[Task], max_budget: FiniteFloat, max_weeks: FiniteFloat) -> dict:
    """核对串行任务的总预算与总周数，利用率 1 表示刚好用尽。"""
    if not tasks or min(max_budget, max_weeks) <= 0:
        raise ValueError("任务不能为空且上限必须为正")
    budget = math.fsum(t.budget for t in tasks)
    weeks = math.fsum(t.weeks for t in tasks)
    conflicts = []
    if budget > max_budget:
        conflicts.append(f"预算超限：{budget:g} > {max_budget:g}")
    if weeks > max_weeks:
        conflicts.append(f"工期超限：{weeks:g} > {max_weeks:g}")
    return dict(total_budget=budget, total_weeks=weeks, is_feasible=not conflicts,
                budget_utilization=budget / max_budget, week_utilization=weeks / max_weeks,
                conflicts=conflicts)


def _ledger():
    path = Path(os.getenv("VERDICT_LEDGER_DB") or ROOT / "data/verdict_ledger.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS verdicts (
        id INTEGER PRIMARY KEY, case_id TEXT, question TEXT, verdict TEXT,
        confidence REAL, flip_condition TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    return db


@mcp.tool()
@validate_call
def record_verdict_ledger(case_id: str, question: str, verdict: str,
                          confidence: FiniteFloat, flip_condition: str) -> dict:
    """追加一条带置信度和翻转条件的裁决。"""
    if not all(x.strip() for x in (case_id, question, verdict, flip_condition)) or not 0 <= confidence <= 1:
        raise ValueError("字段不能为空，置信度须在 0–1 之间")
    with closing(_ledger()) as db, db:
        row = db.execute("""INSERT INTO verdicts(case_id,question,verdict,confidence,flip_condition)
                            VALUES(?,?,?,?,?)""", (case_id, question, verdict, confidence, flip_condition))
        return dict(id=row.lastrowid, case_id=case_id, ok=True)


@mcp.tool()
@validate_call
def query_verdict_ledger(keyword: str = "", limit: int = 5) -> dict:
    """按字面关键词查询最近裁决。"""
    if not 1 <= limit <= 1000:
        raise ValueError("limit 必须为 1–1000")
    with closing(_ledger()) as db:
        rows = db.execute("""SELECT * FROM verdicts WHERE instr(case_id, ?1) OR instr(question, ?1)
                             OR instr(verdict, ?1) OR instr(flip_condition, ?1)
                             ORDER BY id DESC LIMIT ?2""", (keyword, limit))
        records = [dict(row) for row in rows]
        return dict(records=records, count=len(records))


if __name__ == "__main__":
    mcp.run(transport="stdio")
