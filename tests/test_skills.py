from types import SimpleNamespace

import httpx
import pytest

from tribunal_graph.config import Settings
from tribunal_graph.llm.client import extract_token_usage, invoke_structured
from tribunal_graph.schemas import RouteDecision, TribunalEvent
from tribunal_graph.skills_loader.loader import SkillLoader
from tribunal_graph.tools.web_search import web_search


def test_roles():
    loader = SkillLoader()
    ids = [s.id for s in loader.list_skills()]
    assert len(ids) == 4
    prompt, events = loader.build_role_skill_prompt("red_team", ids)
    assert {e["skill_id"] for e in events} == {"premortem-redteam", "evidence-triangulation"}
    assert "事前验尸" in prompt and "三角信源" in prompt and "首席裁决" not in prompt
    assert loader.build_role_skill_prompt("judge", ["premortem-redteam"]) == ("", [])


async def test_json_retry():
    class Fake:
        attempts = 0

        def with_structured_output(self, schema, method):
            assert method == "function_calling"
            raise NotImplementedError

        async def ainvoke(self, messages):
            assert "resolved_mode" in messages[-1]["content"]
            self.attempts += 1
            return SimpleNamespace(content="{}" if self.attempts == 1 else
                                   '```json\n{"resolved_mode":"deep","confidence":0.9,"reason":"复杂"}\n```')

    fake = Fake()
    assert (await invoke_structured(fake, RouteDecision, [])).resolved_mode == "deep"
    assert fake.attempts == 2
    with pytest.raises(RuntimeError, match="3 次"):
        await invoke_structured(lambda _: "invalid", RouteDecision, [])
    raw = '结果 {"resolved_mode":"simple","confidence":1,"reason":"ok"}。'
    assert (await invoke_structured(lambda _: raw, RouteDecision, [])).confidence == 1


def test_settings_and_event(tmp_path, monkeypatch):
    for key in ("LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "LLM_FAST_MODEL", "LLM_MODEL"):
        monkeypatch.delenv(key, raising=False)
    env = tmp_path / ".env"
    env.write_text("LLM_API_KEY=\nDEEPSEEK_API_KEY=test\nOPENAI_API_KEY=other\nLLM_FAST_MODEL=\n")
    settings = Settings(_env_file=env)
    assert settings.llm_api_key == "test" and settings.llm_fast_model == settings.llm_model
    msg = SimpleNamespace(response_metadata={"token_usage": {"prompt_tokens": 2, "completion_tokens": 1}})
    event = TribunalEvent(run_id="a", seq=1, timestamp="2026-01-01T00:00:00Z", type="claim_verified",
                          node="verifier", title="核验", summary="完成", tokens=extract_token_usage(msg))
    assert event.model_dump()["tokens"] == {"input": 2, "output": 1}


async def test_offline_search(monkeypatch):
    async def fail(*args, **kwargs):
        raise httpx.ConnectTimeout("offline")

    monkeypatch.setattr(httpx.AsyncClient, "send", fail)
    for key in (None, "test"):
        result = await web_search("项目", tavily_api_key=key)
        assert not result["ok"] and "ConnectTimeout" in result["error"] and not result["results"]


async def test_search_dedup(monkeypatch):
    async def send(self, request, **kwargs):
        assert request.headers["Authorization"] == "Bearer test"
        rows = [{"url": "https://example.org/a", "content": "字" * 600},
                {"url": "https://example.org/a#section", "content": "重复"}]
        return httpx.Response(200, request=request, json={"results": rows})

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    result = await web_search("项目", tavily_api_key="test")
    assert result["ok"] and len(result["results"]) == 1
    assert len(result["results"][0]["snippet"]) == 500
