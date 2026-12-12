import os
from pathlib import Path
from urllib.parse import quote_plus

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

ROOT = Path(__file__).resolve().parents[1]

if load_dotenv:
    load_dotenv(ROOT / ".env")


def env(name, default=""):
    return os.environ.get(name, default)


class Settings:
    ROOT = ROOT
    RAW_DIR = ROOT / env("RAW_DIR", "data/raw")
    LIGHTRAG_DIR = ROOT / env("LIGHTRAG_DIR", "data/lightrag")
    BENCHMARK_PATH = ROOT / env("BENCHMARK_PATH", "data/eval/benchmark.json")

    POSTGRES_HOST = env("POSTGRES_HOST", "localhost")
    POSTGRES_PORT = env("POSTGRES_PORT", "5432")
    POSTGRES_USER = env("POSTGRES_USER", "postgres")
    POSTGRES_PASSWORD = env("POSTGRES_PASSWORD", "")
    POSTGRES_DB = env("POSTGRES_DB", "graphrag_lightrag")

    OLLAMA_BASE_URL = env("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL = env("OLLAMA_MODEL", "gemma4:e4b")
    OLLAMA_NUM_CTX = int(env("OLLAMA_NUM_CTX", "8192"))
    OLLAMA_TEMPERATURE = float(env("OLLAMA_TEMPERATURE", "0"))
    LLM_DISABLE_THINKING = env("LLM_DISABLE_THINKING", "1") == "1"
    EMBEDDING_MODEL = env("EMBEDDING_MODEL", "bge-m3")
    EMBEDDING_DIM = int(env("EMBEDDING_DIM", "1024"))

    TESSERACT_CMD = env("TESSERACT_CMD", "")
    OCR_LANG = env("OCR_LANG", "rus+eng")
    OCR_DPI = int(env("OCR_DPI", "300"))
    OCR_MIN_CHARS = int(env("OCR_MIN_CHARS", "50"))

    CHUNK_TOKEN_SIZE = int(env("CHUNK_TOKEN_SIZE", "1000"))
    CHUNK_OVERLAP_TOKEN_SIZE = int(env("CHUNK_OVERLAP_TOKEN_SIZE", "100"))
    QUERY_MODE = env("QUERY_MODE", "mix")

    ADMIN_PASSWORD = env("ADMIN_PASSWORD", "")

    @property
    def sqlalchemy_uri(self):
        url = env("DATABASE_URL")
        if url:
            return url
        return (
            f"postgresql+psycopg2://{self.POSTGRES_USER}:{quote_plus(self.POSTGRES_PASSWORD)}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )


settings = Settings()
