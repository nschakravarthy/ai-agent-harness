from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Real environment variables win over .env, which is absent in the Docker
    # image. extra="ignore" because .env also holds keys meant for other
    # consumers, such as ANTHROPIC_API_KEY.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    TITLE: str = "Nexus Backend"
    VERSION: str = "0.1.0"
    DESCRIPTION: str = "FastAPI backend for Nexus, an AI enterprise service management"
    API_PREFIX: str = "/api/v1"
    DEBUG: bool = True
    # Postgres connection. Defaults match the postgres-db service in
    # docker-compose.yml so a local `docker compose up -d postgres-db` works
    # with no .env. In the container, the Dockerfile overrides DB_SERVER with
    # the compose service hostname.
    DB_USER: str = "testadmin"
    DB_PASSWORD: str = "test1234"
    DB_SERVER: str = "localhost"
    DB_PORT: str = "5432"
    DB_NAME: str = "testdb"
    # Signs every JWT, so there is deliberately no default: a committed key would
    # let anyone with the repo forge a token for any user. The length check also
    # rejects an empty value, which would otherwise count as set.
    SECRET_KEY: str = Field(min_length=32)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 1  # 24 hours
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7  # 7 days
    
settings = Settings()

# Postgres only - there is deliberately no SQLite fallback, so a misconfigured
# environment fails loudly instead of silently writing to a local file.
DB_ASYNC_CONNECTION_STR = (
    f"postgresql+asyncpg://{quote_plus(settings.DB_USER)}:{quote_plus(settings.DB_PASSWORD)}"
    f"@{settings.DB_SERVER}:{settings.DB_PORT}/{settings.DB_NAME}"
)

PUBLIC_PATHS = [
    "*/openapi.json",
    "*/docs",
    "*/docs/oauth2-redirect",
    "*/login",
    "*/register",
    "*/refresh",       # Token refresh — called with an expired access token
    "*/health",        # Health check endpoint
    "*/public/*",
    "*/event/",
    "/api/v1/",
    "/api/v1/user/register/",
    "/api/v1/user/login/"            # Wildcard support for public endpoints
]
