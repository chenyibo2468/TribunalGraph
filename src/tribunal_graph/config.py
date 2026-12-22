from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


def get_today_str() -> str:
    dt = date.today()
    return f"{dt.year}-{dt.month:02d}-{dt.day:02d}"


class Settings(BaseSettings):
    # pydantic-settings uses python-dotenv for this source.
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8-sig",
                                      extra="ignore", str_strip_whitespace=True)
    llm_api_key: str = Field("", repr=False)
    deepseek_api_key: str = Field("", repr=False)
    openai_api_key: str = Field("", repr=False)
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_fast_model: str = ""
    llm_structured_mode: Literal["auto", "function_calling", "json"] = "auto"
    llm_timeout_seconds: float = Field(90, gt=0)
    tavily_api_key: str = Field("", repr=False)
    embedding_api_key: str = Field("", repr=False)
    embedding_base_url: str = ""
    embedding_model: str = ""
    max_concurrent_agents: int = Field(3, gt=0)
    max_debate_rounds: int = Field(2, gt=0)
    max_tool_calls_per_agent: int = Field(4, gt=0)
    host: str = "127.0.0.1"
    port: int = Field(8000, gt=0, le=65535)

    @model_validator(mode="after")
    def defaults(self):
        self.llm_api_key = self.llm_api_key or self.deepseek_api_key or self.openai_api_key
        self.llm_fast_model = self.llm_fast_model or self.llm_model
        return self
