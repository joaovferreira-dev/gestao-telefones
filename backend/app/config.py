from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "Gestao de Telefones"
    environment: str = "development"
    database_url: str
    jwt_secret: str
    access_token_minutes: int = 30
    min_attempts_for_priority: int = 5
    cors_origins: str = "http://localhost:5173"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
