from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="VT_", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+asyncpg://vibe:vibe@localhost:5432/vibe_tribe"
    redis_url: str = "redis://localhost:6379/0"
    frontend_origin: str = "http://localhost:3000"
    # Fernet key for encrypting stored OAuth refresh tokens (generate with
    # `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
    token_encryption_key: str = ""

    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    lastfm_api_key: str = ""

    # Apple Music needs a paid Apple Developer account; off until one exists.
    feature_apple: bool = False
    apple_team_id: str = ""
    apple_key_id: str = ""
    apple_private_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
