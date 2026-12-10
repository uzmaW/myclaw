"""Claw configuration. Every value can be overridden with a CLAW_* environment variable."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CLAW_", env_file=".env", extra="ignore"
    )

    # inference
    llm_base_url: str = "http://localhost:8085/v1"
    embed_base_url: str = "http://localhost:8086/v1"
    model: str = "qwen2_5-coder-7b-instruct-q4_k_m"
    temperature: float = 0.3
    max_tokens: int = 2048
    llm_timeout: float = 300.0
    embed_timeout: float = 60.0

    # mail — the local Go sender (`emailer/`) speaks SMTP; the tool shells out to it
    smtp_host: str = "localhost"
    smtp_port: int = 25
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = ""
    smtp_sender_bin: str = "claw-email-sender"
    smtp_timeout: float = 30.0

    # database
    db_url: str = "postgresql://claw_app:claw@localhost:5436/claw"
    embed_dim: int = 384
    db_statement_timeout_ms: int = 5000

    # authentication (for multi-tenant SaaS)
    secret_key: str | None = None  # JWT signing key, auto-generated if not set
    
    # billing (Stripe integration)
    stripe_secret_key: str | None = None
    stripe_webhook_secret: str | None = None
    stripe_price_pro: str | None = None
    stripe_price_enterprise: str | None = None

    # agent
    max_steps: int = 8
    history_messages: int = 14
    auto_approve: bool = False
    approval_timeout: float = 90.0
    tool_output_limit: int = 6000
    python_timeout: float = 30.0
    shell_timeout: float = 60.0

    # sub-agents — hard ceilings applied on top of each specialist's own limits, so an
    # operator on a loaded box can clamp how far a delegated task is allowed to run
    # without editing the catalog.
    subagent_max_steps: int = 8
    subagent_history_messages: int = 12

    # rag — sentence-transformer-mini tops out at 512 tokens (n_ctx_train), and dense
    # CSV text tokenises at ~0.5 tokens/char, so chunks stay well under that.
    chunk_size: int = 800
    chunk_overlap: int = 120
    embed_batch: int = 8
    embed_max_chars: int = 1000
    rag_top_k: int = 6
    rag_min_score: float = 0.25

    # MCP access — leave the token and auth issuer empty for local-only use
    mcp_token: str = ""
    mcp_tenant: str = "default"
    mcp_auth_issuer: str = ""
    mcp_identity_url: str = ""
    mcp_public_url: str = ""
    mcp_required_scope: str = "mcp:tools"
    mcp_auth_timeout: float = 5.0

    # Stockroom sales service (standalone Worker). Empty values disable the tools.
    stockroom_url: str = ""
    stockroom_internal_key: str = ""
    stockroom_timeout: float = 10.0

    # runtime
    workspace: Path = Path("/workspace/data")
    host: str = "0.0.0.0"
    port: int = 8787
    # when true, tool failures include the Python traceback for the model/logs
    debug: bool = False

    @property
    def uploads_dir(self) -> Path:
        return self.workspace / "uploads"

    @property
    def outputs_dir(self) -> Path:
        return self.workspace / "outputs"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def ensure_dirs(settings: Settings | None = None) -> Settings:
    s = settings or get_settings()
    for p in (s.workspace, s.uploads_dir, s.outputs_dir):
        p.mkdir(parents=True, exist_ok=True)
    return s
