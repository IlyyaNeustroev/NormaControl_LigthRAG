# Document GraphRAG на LightRAG

Локальная система анализа корпоративных PDF: OCR → метаданные → граф знаний LightRAG → чек-листы,
процессы, RACI, календарь → веб-интерфейс, оценка качества RAG. 

## Быстрый старт

1. `python -m venv .venv` и активация окружения.
2. `pip install -r requirements.txt`
3. `ollama pull gemma4:e4b` и `ollama pull bge-m3`
4. Установить Tesseract OCR с русским языком.
5. Создать базу PostgreSQL `graphrag_lightrag`.
6. Скопировать `.env.example` в `.env` и заполнить.
7. `python -m app.web.app`, открыть http://localhost:5000/admin и запустить пайплайн.

Шаги пайплайна можно запускать и вручную:

    python -m app.ingestion.parse_documents
    python -m app.extraction.extract_metadata
    python -m app.indexing.build_index
    python -m app.analysis.checklist
    python -m app.process.build_process
