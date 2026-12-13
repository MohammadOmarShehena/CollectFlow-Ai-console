"""Central configuration for the Autonomous AI Product & Engineering Agent platform."""
from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{(ROOT_DIR / 'data' / 'agent_platform.db').as_posix()}"
    llm_provider: str = "auto"  # auto | gemini | openai | anthropic | deterministic_fallback

    gemini_api_key: str = ""
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    gemini_reasoning_model: str = "gemini-3.5-flash"

    openai_api_key: str = ""
    openai_fast_model: str = "gpt-4o-mini"
    openai_reasoning_model: str = "gpt-4o"

    anthropic_api_key: str = ""
    anthropic_fast_model: str = "claude-3-5-haiku-latest"
    anthropic_reasoning_model: str = "claude-3-7-sonnet-latest"

    max_investigation_steps: int = 8
    max_patch_attempts: int = 2
    case_token_budget: int = 60000
    ownership_poll_interval_seconds: int = 30

    sandbox_repo_path: str = str(ROOT_DIR / "sandbox-app")
    sandbox_workspace_path: str = str(ROOT_DIR / "data" / "sandbox_repo")
    sandbox_origin_path: str = str(ROOT_DIR / "data" / "sandbox_origin.git")


settings = Settings()
