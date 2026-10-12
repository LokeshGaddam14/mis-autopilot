from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./mis.db"
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    app_api_key: str = ""  # when set, every endpoint except /health requires X-API-Key
    llm_max_retries: int = 3
    llm_timeout_seconds: float = 30.0
    auto_approve_threshold: float = 0.9
    max_upload_bytes: int = 2_000_000
    max_rows: int = 5000


settings = Settings()
