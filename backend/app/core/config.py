
import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Application
    app_name: str = "Tomato AI Platform"
    app_env: str = "development"
    app_version: str = "1.0.0"
    debug: bool = True

    # Database
    database_url: str
    database_echo: bool = False
    database_pool_size: int = 10
    database_max_overflow: int = 20

    # Redis
    redis_url: str
    redis_max_connections: int = 50
    redis_socket_timeout: float = 5.0

    # API and authentication
    eval_hooks_enabled: bool = False
    api_key_prefix: str = "tomato_"
    admin_api_key: str | None = None
    demo_workspace_enabled: bool = False
    demo_workspace_ttl_hours: int = 24
    demo_workspace_ip_hourly_limit: int = 3
    demo_workspace_rpm: int = 10
    demo_workspace_budget_inr: float = 25.0
    demo_workspace_token_budget: int = 10000
    demo_workspace_blocked_topics: list[str] = Field(default_factory=lambda: ["malware", "credential theft"])

    # CORS
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # Ollama
    ollama_enabled: bool = True
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_api_key: str = "ollama"
    ollama_default_model: str = "qwen2.5:3b"
    ollama_timeout_seconds: float = 120.0
    ollama_input_cost_per_1k_tokens_inr: float = 0.0
    ollama_output_cost_per_1k_tokens_inr: float = 0.0

    # Optional OpenAI-compatible provider
    external_provider_enabled: bool = False
    external_provider_name: str = "openai_compatible"
    external_provider_base_url: str | None = None
    external_provider_api_key: str | None = None
    external_provider_default_model: str | None = None
    external_provider_input_cost_per_1k_tokens_inr: float = 0.0
    external_provider_output_cost_per_1k_tokens_inr: float = 0.0

    # Gemini via Google's OpenAI-compatible endpoint
    gemini_enabled: bool = False
    gemini_api_key: str | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_default_model: str = "gemini-helium"
    gemini_input_cost_per_1k_tokens_inr: float = 0.0
    gemini_output_cost_per_1k_tokens_inr: float = 0.0

    # Rate limiting
    default_rpm_limit: int = 60
    rate_limit_window_seconds: int = 60

    # Budget defaults
    default_budget_inr: float = 1000.0
    default_token_budget: int = 1_000_000
    budget_default_completion_tokens: int = 512
    budget_reservation_ttl_seconds: int = 1800

    # Routing
    default_routing_strategy: str = "best-quality"
    provider_failure_threshold: int = 3
    provider_circuit_reset_seconds: int = 30
    provider_max_retries: int = 2
    provider_retry_base_seconds: float = 0.5

    # Semantic cache
    semantic_cache_enabled: bool = True
    semantic_cache_similarity_threshold: float = 0.92
    semantic_cache_ttl_seconds: int = 3600
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimensions: int = 384

    # Guardrails
    pii_redaction_enabled: bool = True
    json_repair_max_attempts: int = 1

    # Internal gateway URL used by agents; agents must not call providers directly.
    gateway_internal_base_url: str = Field(
        default_factory=lambda: (
            f"http://127.0.0.1:{os.environ.get('PORT', '8000')}"
        )
    )

    # Shadow traffic
    shadow_traffic_enabled: bool = False
    shadow_provider_name: str | None = None
    shadow_model: str | None = None

    # Tracing
    tracing_enabled: bool = True
    trace_queue_name: str = "tomato:trace_events"
    trace_worker_enabled: bool = True
    evaluation_queue_name: str = "tomato:evaluation_jobs"
    evaluation_worker_enabled: bool = False

    # Logging
    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
