import json
import re

import ollama

from app.config import settings

SYSTEM_PROMPT = (
    "Ты — инженер по анализу корпоративной документации. "
    "Анализируй только предоставленный текст, не придумывай факты. "
    "Отвечай строго JSON по заданной схеме."
)

_client = None


def get_client():
    global _client
    if _client is None:
        _client = ollama.Client(host=settings.OLLAMA_BASE_URL, timeout=900)
    return _client


def chat_json(prompt: str, schema: dict, system: str = SYSTEM_PROMPT) -> dict:
    kwargs = dict(
        model=settings.OLLAMA_MODEL,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        format=schema,
        options={"temperature": settings.OLLAMA_TEMPERATURE, "num_ctx": settings.OLLAMA_NUM_CTX},
    )

    if settings.LLM_DISABLE_THINKING:
        try:
            response = get_client().chat(think=False, **kwargs)
        except TypeError:
            response = get_client().chat(**kwargs)
    else:
        response = get_client().chat(**kwargs)

    content = response["message"]["content"] or ""

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            return {}
        try:
            data = json.loads(match.group())
        except json.JSONDecodeError:
            return {}

    return data if isinstance(data, dict) else {}
