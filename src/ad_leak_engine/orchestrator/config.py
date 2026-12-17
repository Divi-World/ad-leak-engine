from pydantic_settings import BaseSettings
class Settings(BaseSettings):
    seed: int = 2399
    db_url: str = "sqlite:///data/db/adleak.db"
    cache_dir: str = "data/cache"
    output_dir: str = "output"
    class Config:
        env_file = ".env"
        extra = "ignore"  # ale_env_extra_ignore


_settings_instance: "Settings | None" = None

def get_settings() -> "Settings":
    """Global settings singleton — lazily constructed on first access."""
    global _settings_instance
    if _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance
