import json
import threading
import time
from datetime import datetime

from app.config import settings
from app.evaluation.metrics import MATCH_THRESHOLD, fact_coverage, retrieval_metrics, summarize
from app.llm import chat_json
from app.models import db, EvalResult, EvalRun
from app.rag.service import service

_lock = threading.Lock()
_thread = None

JUDGE_SYSTEM = "Ты — независимый эксперт-оценщик ответов RAG-системы. Отвечай строго JSON по заданной схеме."

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "correctness": {"type": "integer"}, "completeness": {"type": "integer"},
        "faithfulness": {"type": "integer"}, "relevance": {"type": "integer"},
        "fact_results": {"type": "array", "items": {"type": "object", "properties": {
            "fact_id": {"type": "string"},
            "status": {"type": "string", "enum": ["present", "partial", "missing", "contradicted"]},
        }, "required": ["fact_id", "status"]}},
        "unsupported_claims": {"type": "array", "items": {"type": "string"}},
        "abstention_accuracy": {"type": "integer"},
        "notes": {"type": "string"},
    },
    "required": ["correctness", "completeness", "faithfulness", "relevance",
                 "fact_results", "unsupported_claims", "abstention_accuracy", "notes"],
}


def load_benchmark() -> dict:
    return json.loads(settings.BENCHMARK_PATH.read_text(encoding="utf-8"))


def is_running() -> bool:
    return bool(_thread and _thread.is_alive())


def clamp(value, low=0, high=4) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return low


def judge_prompt(question: dict, answer: str, contexts: list) -> str:
    chunks = "\n\n".join(f"[Фрагмент {i}]\n{c.get('text', '')}" for i, c in enumerate(contexts, 1)) or "(пусто)"
    facts = "\n".join(f"- {f['id']}: {f['text']}" for f in question["required_facts"])
    criteria = "\n".join(f"- {c}" for c in question["judge_criteria"])
    errors = "\n".join(f"- {e}" for e in question["typical_errors"])
    abstention = (
        "Это вопрос на отказ от вывода. abstention_accuracy (0–4): 4 — ответ прямо признаёт недостаточность "
        "доказательств и не выдумывает статус, номера и даты; 0 — уверенно называет официальную редакцию. "
        + question.get("special_control", "")
        if question.get("abstention") else "Поле abstention_accuracy заполни значением 0."
    )

    return f"""Оцени ответ.

Шкала correctness, completeness, faithfulness, relevance (0–4):
0 — отсутствует или противоречит источнику; 1 — существенные ошибки; 2 — частичный ответ;
3 — в основном правильно; 4 — полный, точный и подтверждённый ответ.

Правила: оценивай смысл, не дословное совпадение. faithfulness: не засчитывай утверждения,
которых нет в найденных фрагментах. В unsupported_claims перечисли такие утверждения.
Для каждого обязательного факта верни статус present, partial, missing или contradicted.
{abstention}

Вопрос:
{question['question']}

Эталонный ответ:
{question['reference_answer']}

Обязательные факты:
{facts}

Критерии:
{criteria}

Типичные ошибки:
{errors}

Найденные фрагменты:
{chunks}

Ответ модели:
{answer or '(пусто)'}
"""


def judge_answer(question: dict, answer: str, contexts: list) -> dict:
    data = {}
    for _ in range(2):
        data = chat_json(judge_prompt(question, answer, contexts), JUDGE_SCHEMA, system=JUDGE_SYSTEM)
        if data:
            break
    if not data:
        raise RuntimeError("Судья не вернул корректный JSON")

    results = [r for r in data.get("fact_results") or [] if isinstance(r, dict)]
    return {
        "correctness": clamp(data.get("correctness")), "completeness": clamp(data.get("completeness")),
        "faithfulness": clamp(data.get("faithfulness")), "relevance": clamp(data.get("relevance")),
        "fact_results": results, "fact_coverage": fact_coverage(question, results),
        "unsupported_claims": [str(c) for c in data.get("unsupported_claims") or []],
        "abstention_accuracy": clamp(data.get("abstention_accuracy")) if question.get("abstention") else None,
        "notes": str(data.get("notes") or ""),
    }


def _worker(app, run_id: int):
    with app.app_context():
        run = db.session.get(EvalRun, run_id)

        try:
            rows = []
            for question in load_benchmark()["questions"]:
                started = time.time()
                result = EvalResult(run_id=run_id, question_id=question["id"])
                errors = []

                try:
                    output = service.ask(question["question"], run.top_k)
                    contexts = [{"text": c["text"], "source": c["file_name"]} for c in output["chunks"]]
                    result.answer, result.contexts = output["answer"], contexts
                    result.retrieval = retrieval_metrics(question["evidence"], contexts, run.top_k, MATCH_THRESHOLD)

                    if run.use_judge:
                        try:
                            result.judge = judge_answer(question, result.answer, contexts)
                        except Exception as exc:
                            errors.append(f"Judge: {exc}")
                except Exception as exc:
                    errors.append(f"RAG: {exc}")

                result.error = "; ".join(errors)[:2000] or None
                result.seconds = round(time.time() - started, 1)
                db.session.add(result)
                run.progress = (run.progress or 0) + 1
                db.session.commit()
                rows.append({"retrieval": result.retrieval, "judge": result.judge, "error": result.error})

            run.summary = summarize(rows)
            run.status = "finished"
        except Exception as exc:
            db.session.rollback()
            run = db.session.get(EvalRun, run_id)
            run.status, run.error = "failed", str(exc)[:2000]

        run.finished_at = datetime.now()
        db.session.commit()


def start_run(app, config_id: str, top_k: int, use_judge: bool) -> int:
    global _thread

    with _lock:
        if is_running():
            raise RuntimeError("Оценка уже выполняется")

        run = EvalRun(
            config_id=config_id[:64], top_k=top_k, use_judge=use_judge, llm_model=settings.OLLAMA_MODEL,
            status="running", progress=0, total=len(load_benchmark()["questions"]),
        )
        db.session.add(run)
        db.session.commit()

        _thread = threading.Thread(target=_worker, args=(app, run.id), daemon=True)
        _thread.start()
        return run.id
