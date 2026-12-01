from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str
    API_KEY: str
    BEDROCK_MODEL_ID: str
    DEMAND_WORKER_BATCH_SIZE: int = 1


settings = Settings()
