from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,  # a bad value may hold a password
    )

    database_url: str = "postgresql://localhost:5432/proofpath"
    github_token: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    allowed_origins: str = "http://localhost:3000"
    daily_model_call_limit: int = 200
    session_model_call_limit: int = 80

    @field_validator("database_url")
    @classmethod
    def _is_a_connection_string(cls, value: str) -> str:
        if not value.startswith(("postgresql://", "postgres://")):
            raise ValueError(
                "DATABASE_URL must start with postgresql://. In Supabase, click Connect and copy "
                "the Transaction pooler string, not the project URL."
            )
        if "[YOUR-" in value:
            raise ValueError("DATABASE_URL still has a placeholder where the password goes.")
        if ":[" in value and "]@" in value:
            raise ValueError("DATABASE_URL has square brackets around the password. Remove them.")
        return value

    @property
    def origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
