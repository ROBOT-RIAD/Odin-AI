from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # PostgreSQL
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str
    DB_HOST: str = "localhost"
    DB_PORT: int

    # Cloudinary
    CLOUDINARY_CLOUD_NAME: str
    CLOUDINARY_API_KEY: str
    CLOUDINARY_API_SECRET: str
    MAX_UPLOAD_BYTES: int = 10485760

    # AI models
    GROQ_API_KEY: str
    GEMINI_API_KEY: str
    EMBED_DIM: int = 3072

    # Pinecone
    PINECONE_API_KEY: str
    PINECONE_INDEX_NAME: str = "odin-ai"
    PINECONE_CLOUD: str = "aws"
    PINECONE_REGION: str = "us-east-1"
    PINECONE_READY_TIMEOUT: int = 180
    MIN_RELEVANCE: float = 0.25
    HITL_ENABLED: bool = False
    MEMORY_TURNS: int = 6

    # RIUS observability
    RIUS_API_KEY: str | None = None
    RIUS_SERVICE_NAME: str = "odin-ai"
    RIUS_DISABLED: bool = False
    RIUS_CAPTURE_CONTENT: bool = False





@lru_cache
def settings() -> Settings:
    return Settings()