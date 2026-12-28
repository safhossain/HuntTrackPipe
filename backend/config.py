"""Settings: ``htp.config.json`` (non-secret) + ``.env`` (API keys).

All relative paths in the config are resolved against the repo root (the parent
of this ``backend`` package).
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent.parent
# Override with HTP_CONFIG=<path> (e.g. to point at a scratch Applications dir).
CONFIG_PATH = Path(os.environ.get("HTP_CONFIG", REPO_ROOT / "htp.config.json"))


class JevSettings(BaseModel):
    model: str = "jev-1.13.0"
    base_url: str = "https://api.typesafe.ai"
    # Low on purpose: an extra schema field only costs a `null`, a missing one loses data.
    noul_include_threshold: float = 0.35
    # At or above this, Work_Mode / Employment_Type are written from Jev without the LLM.
    choice_direct_confidence: float = 0.7
    doc_noul_threshold: float = 0.5
    job_posting_warn_below: float = 0.5
    timeout_s: float = 30.0
    max_attempts: int = 3


ModelProvider = Literal["anthropic", "openai", "ollama"]
TaskName = Literal["extraction", "reextraction", "qa", "qa_review", "salary_research"]


class LLMSettings(BaseModel):
    extract_provider: ModelProvider = "anthropic"
    extract_model: str = "claude-haiku-5-5"
    qa_model: str = "claude-haiku-5-5"
    effort: str = "low"
    max_tokens: int = 2048
    token_warn: int = 80_000  # Haiku's price jumps 5x above 100k input tokens; warn before the cliff


class OpenAISettings(BaseModel):
    extract_model: str = "gpt-6-luna"
    qa_model: str = "gpt-6-luna"
    effort: str = "none"
    max_tokens: int = 2048
    token_warn: int = 80_000  # Haiku's price jumps 5x above 100k input tokens; warn before the cliff


class OllamaSettings(BaseModel):
    """Local Ollama server (http://127.0.0.1:11434). ``think=False`` keeps qwen3.5 fast."""

    base_url: str = "http://127.0.0.1:11434"
    extract_model: str = "qwen3.5:9b"
    qa_model: str = "qwen3.5:9b"
    review_model: str = "qwen3.5:9b"
    think: bool = False
    num_ctx: int | None = None
    timeout_s: float = 120.0
    max_tokens: int = 2048
    token_warn: int = 6_500


class TaskRoute(BaseModel):
    """Optional per-task override; None inherits the global provider / provider's task model."""

    provider: ModelProvider | None = None
    model: str | None = None


class TaskRoutingSettings(BaseModel):
    extraction: TaskRoute = Field(default_factory=TaskRoute)
    reextraction: TaskRoute = Field(default_factory=TaskRoute)
    qa: TaskRoute = Field(default_factory=TaskRoute)
    qa_review: TaskRoute = Field(default_factory=lambda: TaskRoute(provider="ollama"))
    salary_research: TaskRoute = Field(default_factory=TaskRoute)


class QAPiiSettings(BaseModel):
    """Categories flagged and replaced with [PLACEHOLDERS] when banking Q/As."""

    contact_info: bool = True
    address: bool = True
    full_name: bool = True
    third_party_names: bool = True
    linkedin_url: bool = True
    drive_url: bool = True
    github_url: bool = False
    portfolio_url: bool = False
    other_urls: bool = False
    past_employers: bool = False
    city_location: bool = False
    custom_terms: bool = True
    legal_visa: bool = False
    specific_dates: bool = False
    school_names: bool = False


class QASettings(BaseModel):
    bank_path: Path = Path("JobHunting/qa_bank.json")
    pii_terms_path: Path = Path("JobHunting/pii_terms.json")
    # Plan B (default): standalone fastembed + deterministic/blocklist PII modal.
    # Plan C (opt-in): adds local Ollama review for contextual PII, contradictions & coupling.
    review_mode: Literal["plan_b", "plan_c"] = "plan_b"
    similarity_backend: Literal["fastembed", "tfidf"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    similarity_warn_threshold: float = 0.62
    top_k_factual: int = 4
    max_voice_samples: int = 3
    bank_token_budget: int = 1800
    pii: QAPiiSettings = Field(default_factory=QAPiiSettings)


class FxSettings(BaseModel):
    """Exchange rates for the Compensation number line (backend/fx.py): Frankfurter's public instance."""

    base_url: str = "https://api.frankfurter.dev/v1"
    timeout_s: float = 10.0


class FileSettings(BaseModel):
    image_dpi: int = 150
    soffice_path: str | None = None


class Settings(BaseModel):
    applications_dir: Path = Path("JobHunting/Applications")
    tracker_path: Path = Path("JobHunting/Applications/job_application_tracker.xlsx")
    candidate_name: str = "Candidate Name"
    candidate_context_path: Path = Path("JobHunting/candidate_context.txt")
    # Where you are based (e.g. "Toronto, ON, Canada"). Extraction uses it to pick the pay band
    # that applies to you when a posting lists bands by location. Blank: the first band is used.
    candidate_location: str = ""
    jev: JevSettings = Field(default_factory=JevSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    openai: OpenAISettings = Field(default_factory=OpenAISettings)
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    routing: TaskRoutingSettings = Field(default_factory=TaskRoutingSettings)
    qa: QASettings = Field(default_factory=QASettings)
    files: FileSettings = Field(default_factory=FileSettings)
    fx: FxSettings = Field(default_factory=FxSettings)
    backups_keep: int = 10
    # Editable dropdown lists (Application_Status, Outcome, Applied_Through, Found_From).
    # Absent keys fall back to shipped defaults in columns.DEFAULT_OPTIONS.
    options: dict[str, list[str]] = Field(default_factory=dict)

    @property
    def selected_llm(self) -> LLMSettings | OpenAISettings | OllamaSettings:
        if self.llm.extract_provider == "openai":
            return self.openai
        if self.llm.extract_provider == "ollama":
            return self.ollama
        return self.llm

    def provider_default_model(self, provider: ModelProvider, task: TaskName) -> str:
        if provider == "openai":
            return self.openai.extract_model if task in ("extraction", "reextraction") else self.openai.qa_model
        if provider == "ollama":
            if task == "qa_review":
                return self.ollama.review_model
            return self.ollama.extract_model if task in ("extraction", "reextraction") else self.ollama.qa_model
        return self.llm.extract_model if task in ("extraction", "reextraction") else self.llm.qa_model

    def resolve_task(self, task: TaskName) -> tuple[ModelProvider, str]:
        route: TaskRoute = getattr(self.routing, task)
        provider: ModelProvider = route.provider or self.llm.extract_provider
        model = (route.model or "").strip() or self.provider_default_model(provider, task)
        return provider, model

    def _abs(self, p: Path) -> Path:
        return p if p.is_absolute() else (REPO_ROOT / p).resolve()

    @property
    def applications_abs(self) -> Path:
        return self._abs(self.applications_dir)

    @property
    def tracker_abs(self) -> Path:
        return self._abs(self.tracker_path)

    @property
    def candidate_context_abs(self) -> Path:
        return self._abs(self.candidate_context_path)

    @property
    def qa_bank_abs(self) -> Path:
        return self._abs(self.qa.bank_path)

    @property
    def pii_terms_abs(self) -> Path:
        return self._abs(self.qa.pii_terms_path)


def load_settings(path: Path = CONFIG_PATH) -> Settings:
    load_dotenv(REPO_ROOT / ".env")
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # tolerate BOM from Windows editors
        return Settings.model_validate(data)
    return Settings()


@lru_cache(maxsize=1)
def settings() -> Settings:
    return load_settings()


def api_key(name: str) -> str:
    """Return an API key from the environment or raise a readable error."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is not set. Add it to {REPO_ROOT / '.env'}.")
    return value
