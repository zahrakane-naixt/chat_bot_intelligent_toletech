from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    mongo_url: str
    db_name: str = "test"
    anthropic_api_key: str
    anthropic_model: str = "claude-sonnet-5"

    class Config:
        env_file = ".env"


settings = Settings()