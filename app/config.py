import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
# FOLLOWTHROUGH_DATA_DIR lets tests (and multiple installs) use an isolated data dir
DATA_DIR = Path(os.environ.get("FOLLOWTHROUGH_DATA_DIR") or (ROOT / "data"))
OUTBOX_DIR = DATA_DIR / "outbox"
UPLOAD_DIR = DATA_DIR / "uploads"
ARTIFACT_DIR = DATA_DIR / "artifacts"
DB_PATH = DATA_DIR / "followthrough.db"
ML_DIR = ROOT / "ml"
TEMPLATE_DIR = ROOT / "app" / "templates"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    slack_webhook_url: str = ""
    slack_bot_token: str = ""
    slack_default_channel: str = "#team-followthrough"
    slack_signing_secret: str = ""
    # JSON map email -> Slack user id, e.g. {"priya@startup.example":"U0123"}
    slack_email_map: str = "{}"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "followthrough@localhost"
    nudge_max_per_day: int = 1
    nudge_max_ignored: int = 2
    quiet_hours_start: int = 22
    quiet_hours_end: int = 8
    base_url: str = "http://127.0.0.1:8765"
    database_url: str = f"sqlite:///{DB_PATH}"

    # --- LLM gateway (selective generative AI) ---------------------------
    # LOCAL_ONLY | HYBRID | AI_ENHANCED  (default HYBRID, conservative budget)
    llm_mode: str = "HYBRID"
    llm_max_calls_per_task: int = 1
    llm_daily_token_budget: int = 30000
    llm_max_output_tokens: int = 900
    llm_max_input_chars: int = 6000
    # Estimated USD per 1K tokens — configurable; shown as an *estimate*
    llm_cost_input_per_1k: float = 0.00015
    llm_cost_output_per_1k: float = 0.0006

    # --- ML / NLP ---------------------------------------------------------
    # 0 = use the threshold calibrated by scripts/train_intent.py (out-of-fold, train split)
    intent_confidence_threshold: float = 0.0
    # Comma-separated names/emails/Slack IDs allowed to approve any deliverable
    approver_admins: str = "Noah,noah@startup.example"
    default_workspace: str = "T_DEMO"


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
OUTBOX_DIR.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)
ARTIFACT_DIR.mkdir(exist_ok=True)