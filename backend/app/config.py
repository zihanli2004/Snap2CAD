"""Global application configuration loaded from environment / .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Application settings with cross-platform pathlib paths."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Vision-Language Model (Parser + VQGA Visual Critic)
    vlm_base_url: str = Field(default="https://api.openai.com/v1")
    vlm_api_key: str = Field(default="")
    vlm_model: str = Field(default="gpt-4o")

    # Optional dedicated Code Reasoning LLM (defaults to VLM when empty)
    code_llm_base_url: str = Field(default="")
    code_llm_api_key: str = Field(default="")
    code_llm_model: str = Field(default="")
    code_llm_supports_vision: bool = Field(default=False)

    # LLM Client Behavior
    llm_timeout_seconds: int = Field(default=180, ge=10, le=600)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    llm_max_tokens: int = Field(default=16384, ge=256, le=65536)
    llm_extra_body_json: str = Field(default="")
    code_llm_extra_body_json: str = Field(default="")

    # Dual-loop & Inference-Time Scaling Budgets
    num_initial_candidates: int = Field(default=2, ge=1, le=4)
    max_compile_retries: int = Field(default=4, ge=1, le=10)
    max_visual_rounds: int = Field(default=3, ge=1, le=8)
    nl_edit_compile_retries: int = Field(default=2, ge=1, le=6)
    cad_exec_timeout_seconds: int = Field(default=15, ge=3, le=120)

    # Multimodal Routing & Algorithmic Enhancements
    visual_synth_hybrid_branch: bool = Field(default=True)
    visual_refine_use_vlm: bool = Field(default=True)
    enable_numerical_param_opt: bool = Field(default=True)
    numerical_param_opt_max_evals: int = Field(default=6, ge=0, le=20)
    enable_geometric_consensus: bool = Field(default=True)

    # Geometric Validation Thresholds
    hard_dim_error_threshold: float = Field(default=0.05, gt=0.0, le=1.0)
    soft_ratio_error_threshold: float = Field(default=0.15, gt=0.0, le=1.0)

    # Image Preprocessing & Offscreen Rendering
    image_max_edge: int = Field(default=1280, ge=256, le=4096)
    enable_foreground_cleanup: bool = Field(default=False)
    render_prefer_pyvista: bool = Field(default=True)
    render_image_size: int = Field(default=1024, ge=512, le=2048)

    # Server & Storage
    backend_host: str = Field(default="127.0.0.1")
    backend_port: int = Field(default=8000, ge=1, le=65535)
    max_workers: int = Field(default=2, ge=1, le=8)
    cors_origins: str = Field(default="http://127.0.0.1:8000,http://localhost:8000")
    data_dir: str = Field(default="data")

    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT

    @property
    def backend_root(self) -> Path:
        return BACKEND_ROOT

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        return p if p.is_absolute() else (PROJECT_ROOT / p)

    @property
    def db_path(self) -> Path:
        return self.data_path / "snap2cad.db"

    @property
    def workspace_dir(self) -> Path:
        return self.data_path / "workspace"

    @property
    def prompts_dir(self) -> Path:
        return Path(__file__).resolve().parent / "agents" / "prompts"

    @property
    def effective_code_base_url(self) -> str:
        return self.code_llm_base_url.strip() or self.vlm_base_url.strip()

    @property
    def effective_code_api_key(self) -> str:
        return self.code_llm_api_key.strip() or self.vlm_api_key.strip()

    @property
    def effective_code_model(self) -> str:
        return self.code_llm_model.strip() or self.vlm_model.strip()

    @property
    def is_vlm_configured(self) -> bool:
        return bool(self.vlm_api_key.strip() and self.vlm_base_url.strip() and self.vlm_model.strip())

    @property
    def cors_origin_list(self) -> list[str]:
        raw = self.cors_origins.strip()
        if not raw or raw == "*":
            return ["*"]
        return [item.strip() for item in raw.split(",") if item.strip()]

    def ensure_directories(self) -> None:
        self.data_path.mkdir(parents=True, exist_ok=True)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


def apply_runtime_overrides(
    *,
    vlm_base_url: Optional[str] = None,
    vlm_api_key: Optional[str] = None,
    vlm_model: Optional[str] = None,
    code_llm_base_url: Optional[str] = None,
    code_llm_api_key: Optional[str] = None,
    code_llm_model: Optional[str] = None,
) -> Settings:
    """Apply runtime LLM overrides in-memory (without writing secrets to git-tracked files)."""
    s = get_settings()
    if vlm_base_url is not None:
        s.vlm_base_url = vlm_base_url.strip()
    if vlm_api_key is not None:
        s.vlm_api_key = vlm_api_key.strip()
    if vlm_model is not None:
        s.vlm_model = vlm_model.strip()
    if code_llm_base_url is not None:
        s.code_llm_base_url = code_llm_base_url.strip()
    if code_llm_api_key is not None:
        s.code_llm_api_key = code_llm_api_key.strip()
    if code_llm_model is not None:
        s.code_llm_model = code_llm_model.strip()
    return s
