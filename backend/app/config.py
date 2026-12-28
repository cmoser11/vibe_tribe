import base64
import hashlib
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-insecure-session-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="VT_", extra="ignore")

    env: str = "dev"
    # SQLite needs no setup for local dev; use Postgres (postgresql+asyncpg://...) in prod.
    database_url: str = "sqlite+aiosqlite:///./vibe_tribe.db"
    redis_url: str = "redis://localhost:6379/0"
    # Spotify only accepts loopback redirect URIs as 127.0.0.1 (not "localhost"), so local
    # dev uses 127.0.0.1 everywhere to keep the session cookie on one host.
    api_origin: str = "http://127.0.0.1:8000"
    frontend_origin: str = "http://127.0.0.1:3000"

    session_secret: str = DEV_SECRET
    # Fernet key for OAuth tokens at rest. Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    token_encryption_key: str = ""

    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    lastfm_api_key: str = ""
    # Audius: open API, no key needed for public data; requests name the app.
    feature_audius: bool = True
    audius_app_name: str = "vibetribe"
    # SoundCloud: discovery only (its API terms forbid mixing it with other services
    # or storing its content). Off until credentials exist (needs an Artist Pro account).
    soundcloud_client_id: str = ""
    soundcloud_client_secret: str = ""

    # Apple Music needs a paid Apple Developer account; off until one exists.
    feature_apple: bool = False
    apple_team_id: str = ""
    apple_key_id: str = ""
    apple_private_key: str = ""

    @property
    def feature_soundcloud(self) -> bool:
        return bool(self.soundcloud_client_id and self.soundcloud_client_secret)

    @property
    def is_dev(self) -> bool:
        return self.env == "dev"

    def redirect_uri(self, provider: str) -> str:
        return f"{self.api_origin}/auth/{provider}/callback"

    @property
    def fernet_key(self) -> str:
        if self.token_encryption_key:
            return self.token_encryption_key
        # Dev only: derive a stable key so stored tokens survive restarts.
        digest = hashlib.sha256(self.session_secret.encode()).digest()
        return base64.urlsafe_b64encode(digest).decode()

    @model_validator(mode="after")
    def _require_secrets_outside_dev(self) -> "Settings":
        if not self.session_secret:  # blank line copied from .env.example
            self.session_secret = DEV_SECRET
        if not self.is_dev:
            if self.session_secret == DEV_SECRET:
                raise ValueError("VT_SESSION_SECRET must be set outside dev")
            if not self.token_encryption_key:
                raise ValueError("VT_TOKEN_ENCRYPTION_KEY must be set outside dev")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
