import asyncio
import dataclasses
import threading


from app.config import settings
from app.rag.factory import create_rag, stamp_value


NO_INDEX = "Индекс ещё не построен. Запустите пайплайн на странице «Администрирование»."


USER_PROMPT = (
    "Отвечай на русском языке. Опирайся только на найденные фрагменты. "
    "Называй документы по коду и названию. Если данных недостаточно, прямо скажи об этом. "
    "Если документ утратил силу или заменён другим, сообщи об этом."
)



def make_param(top_k: int, retrieval_only: bool = False):
    from lightrag import QueryParam

    if retrieval_only:
        # для оценки поиска: чанки не должны обрезаться бюджетом LLM
        budget = dict(max_entity_tokens=1000, max_relation_tokens=1000, max_total_tokens=30000)
    else:
        # для ответа: граф получает мало, остальное достаётся чанкам
        budget = dict(
            max_entity_tokens=500,
            max_relation_tokens=800,
            max_total_tokens=max(2000, settings.OLLAMA_NUM_CTX - 1500),
        )

    wanted = dict(
        mode=settings.QUERY_MODE,
        top_k=20,
        chunk_top_k=top_k,
        user_prompt=USER_PROMPT,
        **budget,
    )
    known = {f.name for f in dataclasses.fields(QueryParam)}

    dropped = [k for k in wanted if k not in known]
    if dropped:
        print(f"QueryParam: версия LightRAG не поддерживает параметры {dropped}")

    return QueryParam(**{k: v for k, v in wanted.items() if k in known})



class RagService:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.guard = threading.Lock()
        self.rag = None
        self.stamp = None


    async def _ensure(self):
        stamp = stamp_value()


        if self.rag is None or stamp != self.stamp:
            # старый экземпляр не закрываем: иначе он мог бы перезаписать свежие файлы индекса
            self.rag = await create_rag(for_query=True)
            self.stamp = stamp


        return self.rag


    async def _ask(self, question: str, top_k: int):
        if stamp_value() is None:
            return {"answer": NO_INDEX, "chunks": []}


        rag = await self._ensure()
        chunks = []


        try:
            data = await rag.aquery_data(question, param=make_param(top_k, retrieval_only=True))
            for item in (data.get("data") or {}).get("chunks", [])[:top_k]:
                chunks.append({
                    "text": item.get("content") or "",
                    "file_name": item.get("file_path") or "",
                })
        except Exception as exc:
            print(f"aquery_data недоступен: {exc}")


        answer = await rag.aquery(question, param=make_param(top_k))
        return {"answer": answer if isinstance(answer, str) else str(answer), "chunks": chunks}


    def ask(self, question: str, top_k: int = 5):
        with self.guard:
            future = asyncio.run_coroutine_threadsafe(self._ask(question, top_k), self.loop)
            return future.result(timeout=1800)



service = RagService()