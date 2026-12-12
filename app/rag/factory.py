import dataclasses

from app.config import settings

STAMP_FILE = settings.LIGHTRAG_DIR / ".index_stamp"

ENTITY_TYPES = [
    "документ", "процесс", "роль", "подразделение", "информационная система",
    "срок", "документооборот", "стандарт", "мероприятие",
]


def touch_stamp():
    settings.LIGHTRAG_DIR.mkdir(parents=True, exist_ok=True)
    STAMP_FILE.write_text("ok", encoding="utf-8")


def stamp_value():
    return STAMP_FILE.stat().st_mtime if STAMP_FILE.exists() else None


async def create_rag(for_query: bool = False):
    from lightrag import LightRAG
    from lightrag.llm.ollama import ollama_embed, ollama_model_complete
    from lightrag.utils import EmbeddingFunc

    settings.LIGHTRAG_DIR.mkdir(parents=True, exist_ok=True)
    raw_embed = getattr(ollama_embed, "func", ollama_embed)

    async def embed(texts):
        return await raw_embed(texts, embed_model=settings.EMBEDDING_MODEL, host=settings.OLLAMA_BASE_URL)

    llm_kwargs = {
        "host": settings.OLLAMA_BASE_URL,
        "options": {"num_ctx": settings.OLLAMA_NUM_CTX, "temperature": settings.OLLAMA_TEMPERATURE},
        "timeout": 900,
    }
    if settings.LLM_DISABLE_THINKING:
        llm_kwargs["think"] = False

    wanted = dict(
        working_dir=str(settings.LIGHTRAG_DIR),
        llm_model_func=ollama_model_complete,
        llm_model_name=settings.OLLAMA_MODEL,
        llm_model_max_token_size=settings.OLLAMA_NUM_CTX,
        llm_model_max_async=1,
        llm_model_kwargs=llm_kwargs,
        embedding_func=EmbeddingFunc(embedding_dim=settings.EMBEDDING_DIM, max_token_size=8192, func=embed),
        embedding_func_max_async=2,
        chunk_token_size=settings.CHUNK_TOKEN_SIZE,
        chunk_overlap_token_size=settings.CHUNK_OVERLAP_TOKEN_SIZE,
        entity_extract_max_gleaning=0,
        addon_params={"language": "Russian", "entity_types": ENTITY_TYPES},
        # при запросах кэш выключен: так ответы всегда свежие, а файл кэша индексации не перезаписывается
        enable_llm_cache=not for_query,
    )

    known = {f.name for f in dataclasses.fields(LightRAG)}
    rag = LightRAG(**{k: v for k, v in wanted.items() if k in known})

    await rag.initialize_storages()

    try:
        from lightrag.kg.shared_storage import initialize_pipeline_status
        await initialize_pipeline_status()
    except ImportError:
        pass

    return rag
