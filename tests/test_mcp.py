import pytest

from tribunal_graph.mcp_server.client import DecisionCalcMCPClient


async def test_stdio_tools(tmp_path, monkeypatch):
    path = tmp_path / "裁决.db"
    monkeypatch.setenv("VERDICT_LEDGER_DB", str(path))
    async with DecisionCalcMCPClient() as client:
        names = {t.name for t in await client.list_tools()}
        assert names == {"weighted_decision_matrix", "monte_carlo_sensitivity",
                         "timeline_budget_audit", "record_verdict_ledger", "query_verdict_ledger"}
        call = client.call_tool
        matrix = dict(options=[dict(name="甲", scores={"成本": 8, "收益": 6}),
                               dict(name="乙", scores={"成本": 4, "收益": 10})],
                      criteria=[dict(name="成本", weight=3), dict(name="收益", weight=1)])
        result = await call("weighted_decision_matrix", matrix)
        assert result["normalized_weights"] == {"成本": .75, "收益": .25}
        assert result["ranking"][0] == dict(name="甲", score=7.5, contributions={"成本": 6, "收益": 1.5})
        assert result["margin"] == 2
        matrix["options"][0]["scores"]["成本"] = 11
        with pytest.raises(ValueError):
            await call("weighted_decision_matrix", matrix)

        args = dict(base_option_a=8, base_option_b=7, seed=42,
                    factors=[dict(name="风险", impact_a_min=-3, impact_a_max=3,
                                  impact_b_min=0, impact_b_max=0),
                             dict(name="常量", impact_a_min=1, impact_a_max=1,
                                  impact_b_min=1, impact_b_max=1)])
        sim = await call("monte_carlo_sensitivity", args)
        assert sim == await call("monte_carlo_sensitivity", args)
        assert .62 < sim["option_a_win_rate"] < .71
        assert sim["delta_p10"] < sim["delta_p50"] < sim["delta_p90"]
        top = sim["top_flip_factors"][0]
        assert top["name"] == "风险" and top["flip_threshold"] == -1 and top["sensitivity"] > 0

        audit = dict(tasks=[dict(name="研发", budget=30000, weeks=12),
                            dict(name="测试", budget=12000, weeks=10)], max_budget=35000, max_weeks=16)
        result = await call("timeline_budget_audit", audit)
        assert not result["is_feasible"] and len(result["conflicts"]) == 2
        assert result["total_budget"] == 42000 and result["budget_utilization"] == 1.2
        assert result["total_weeks"] == 22 and result["week_utilization"] == 22 / 16
        tools = {t.name: t for t in await client.to_langchain_tools()}
        assert await tools["timeline_budget_audit"].ainvoke(audit) == result
        entry = dict(case_id="1", question="智剪立项？", verdict="暂缓", confidence=.9,
                     flip_condition="缩减预算")
        assert (await call("record_verdict_ledger", entry))["ok"]
        assert path.exists()
    with pytest.raises(RuntimeError):
        await client.list_tools()
    async with DecisionCalcMCPClient() as second:
        result = await second.call_tool("query_verdict_ledger", {"keyword": "智剪"})
        assert result["count"] == 1 and entry.items() <= result["records"][0].items()
        assert (await second.call_tool("query_verdict_ledger", {"keyword": "%"}))["count"] == 0


async def test_timeout_cleanup():
    client = DecisionCalcMCPClient(timeout=0)
    with pytest.raises(TimeoutError):
        async with client:
            pytest.fail("Initialization should time out")
    with pytest.raises(RuntimeError):
        await client.list_tools()
