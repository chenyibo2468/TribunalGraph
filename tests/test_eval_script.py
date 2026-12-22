import os
import subprocess
import sys

from tribunal_graph.config import ROOT


def run_script(output, *args):
    env = dict(os.environ, PYTHONUTF8="1", LLM_API_KEY="", DEEPSEEK_API_KEY="", OPENAI_API_KEY="",
               VERDICT_LEDGER_DB=str(output.parent / "user.db"))
    return subprocess.run(
        [sys.executable, "scripts/run_eval_cases.py", *args, "--output", str(output)],
        cwd=ROOT, env=env, capture_output=True, encoding="utf-8", timeout=120,
    )


def test_offline_eval_report(tmp_path):
    output = tmp_path / "reports" / "report.md"
    run = run_script(output, "--mode", "offline")
    assert run.returncode == 0, run.stdout + run.stderr
    assert output.is_file() and output.stat().st_size
    assert not (output.parent / "user.db").exists()
    report = output.read_text(encoding="utf-8")
    assert "离线回归模式（FakeLLM + 真实 RAG/MCP/Skills）" in report
    assert "公网检索：关闭" in report
    summary, details = report.split("## 分用例详单")
    assert "## 汇总表" in summary
    for label in ("耗时(s)", "Token", "RAG / MCP", "verified / total_claims", "交叉质证",
                  "翻转条件数", "隔离错误数"):
        assert label in summary
    for case_id, mode, cross in [
        ("case1_offer_deep", "deep", "否"),
        ("case2_startup_deep", "deep", "否"),
        ("case3_research_deep", "deep", "是"),
        ("case4_quick_simple", "simple", "否"),
    ]:
        row = next(line for line in summary.splitlines() if line.startswith(f"| {case_id} |"))
        cols = [cell.strip() for cell in row.strip("|").split("|")]
        assert cols[1:3] == [f"{mode} → {mode}", "通过"]
        verified, total = map(int, cols[6].split("/"))
        assert verified == total > 0
        assert cols[7] == cross and int(cols[8]) > 0 and cols[9] == "0"
        assert f"### {case_id}" in details
    for field in ("route_reason", "flip_conditions", "证据来源", "最终裁决摘要", "verdict-precision"):
        assert details.count(field) == 4
    for source in ("01_career_offer_comparison.md", "02_ai_agent_startup_prd.md",
                   "03_cuc_grad_research_options.md", "weighted_decision_matrix", "timeline_budget_audit"):
        assert source in details
    assert '"total_budget": 42000' in details and '"total_weeks": 22' in details
    assert '"is_feasible": false' in details


def test_live_without_key(tmp_path):
    output = tmp_path / "live.md"
    run = run_script(output, "--mode", "live", "--cases", "case2_startup_deep")
    assert run.returncode == 2 and "LLM_API_KEY" in run.stderr
    assert not output.exists()


def test_case_failure_does_not_stop_batch(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import run_eval_cases as evaluator

    original_run = evaluator.run_tribunal

    async def fail_first(question, **kwargs):
        if question == evaluator.CASES["case1_offer_deep"].question:
            raise RuntimeError("private error text")
        return await original_run(question, **kwargs)

    output = tmp_path / "subset.md"
    monkeypatch.setattr(evaluator, "run_tribunal", fail_first)
    monkeypatch.setattr(sys, "argv", ["run_eval_cases.py", "--cases", "case1_offer_deep",
                                     "case4_quick_simple", "--no-web", "--output", str(output)])
    assert evaluator.main() == 1
    report = output.read_text(encoding="utf-8")
    assert "### case1_offer_deep · 失败" in report
    assert "RuntimeError" in report and "private error text" not in report
    assert "### case4_quick_simple · 通过" in report
    assert "case2_startup_deep" not in report and "case3_research_deep" not in report
