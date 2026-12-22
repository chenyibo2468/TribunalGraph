import asyncio
import inspect
import json
import re

from langchain_openai import ChatOpenAI

from ..config import Settings


def create_chat_model(settings: Settings, fast=False, temperature=0.2) -> ChatOpenAI:
    if not settings.llm_api_key:
        raise ValueError("未配置 LLM_API_KEY、DEEPSEEK_API_KEY 或 OPENAI_API_KEY")
    return ChatOpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url,
                      model=settings.llm_fast_model if fast else settings.llm_model,
                      temperature=temperature, timeout=settings.llm_timeout_seconds)


async def _call(model, messages):
    method = getattr(model, "ainvoke", None) or getattr(model, "invoke", model)
    value = (method(messages) if inspect.iscoroutinefunction(method)
             else await asyncio.to_thread(method, messages))
    return await value if inspect.isawaitable(value) else value


async def invoke_structured(model, schema, messages, structured_mode="auto", max_retries=2):
    if structured_mode not in ("auto", "function_calling", "json") or max_retries < 0:
        raise ValueError("Invalid structured_mode or max_retries")
    if structured_mode != "json" and hasattr(model, "with_structured_output"):
        try:
            bound = model.with_structured_output(schema, method="function_calling")
            return schema.model_validate(await _call(bound, messages))
        except Exception:
            # Some compatible endpoints advertise tools but cannot enforce the schema.
            pass

    prompt = "严格遵循以下 JSON Schema，只返回一个 JSON 对象："
    prompt += json.dumps(schema.model_json_schema(), ensure_ascii=False)
    history = [messages] if isinstance(messages, str) else list(messages)
    history.append({"role": "user", "content": prompt})
    for attempt in range(max_retries + 1):
        try:
            result = await _call(model, history)
            if isinstance(result, (schema, dict)):
                return schema.model_validate(result)
            raw = getattr(result, "content", result)
            block = re.search(r"```json\s*(.*?)```", raw, re.I | re.S)
            payload = block[1] if block else raw[raw.index("{"):raw.rindex("}") + 1]
            return schema.model_validate_json(payload.strip())
        except Exception as exc:
            if attempt == max_retries:
                raise RuntimeError(
                    f"{schema.__name__}: JSON 回退 {attempt + 1} 次失败 ({type(exc).__name__})"
                ) from exc


def extract_token_usage(ai_message) -> dict[str, int]:
    metadata = getattr(ai_message, "response_metadata", {}) or {}
    usage = (getattr(ai_message, "usage_metadata", None)
             or metadata.get("token_usage") or metadata.get("usage") or {})
    return {"input": int(usage.get("input_tokens", usage.get("prompt_tokens")) or 0),
            "output": int(usage.get("output_tokens", usage.get("completion_tokens")) or 0)}
