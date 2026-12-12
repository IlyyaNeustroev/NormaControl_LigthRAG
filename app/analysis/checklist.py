import json
from datetime import datetime

from app.config import settings
from app.llm import chat_json
from app.models import db, Document, ChecklistItem, Finding
from app.utils import max_context_chars, norm, split_text, to_float, to_int, to_text

CRITERIA = [
    "цель документа", "роли и ответственность", "входы процесса", "выходы процесса",
    "измеримые показатели", "сроки выполнения", "порядок эскалации",
    "актуальность ссылок", "корректность оформления",
]
STATUS_RANK = {"red": 0, "yellow": 1, "green": 2}
FINDING_TYPES = {
    "version_conflict", "internal_inconsistency", "methodological_gap", "formatting_defect",
}
SEVERITIES = {"low", "medium", "high", "critical"}
MAX_ATTEMPTS = 2

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {"type": "array", "items": {"type": "object", "properties": {
            "criterion": {"type": "string"},
            "status": {"type": "string", "enum": ["green", "yellow", "red"]},
            "score": {"type": "number"},
            "evidence": {"type": "string"},
            "recommendation": {"type": "string"},
        }, "required": ["criterion", "status", "score", "evidence", "recommendation"]}},
        "findings": {"type": "array", "items": {"type": "object", "properties": {
            "finding_type": {"type": "string", "enum": sorted(FINDING_TYPES)},
            "severity": {"type": "string", "enum": ["low", "medium", "high", "critical"]},
            "priority": {"type": "integer"},
            "title": {"type": "string"},
            "description": {"type": "string"},
            "evidence": {"type": "string"},
            "recommendation": {"type": "string"},
        }, "required": ["finding_type", "severity", "priority", "title", "description", "evidence", "recommendation"]}},
    },
    "required": ["items", "findings"],
}


def normalize_score(value) -> float:
    score = to_float(value)
    if score > 1:
        score = score / 100 if score <= 100 else 1.0
    return min(max(score, 0.0), 1.0)


def build_prompt(part, index, total):
    note = ""
    if total > 1:
        note = (
            f"\nЭто часть {index} из {total} документа. Критерии, которых нет в этой части, помечай как red: "
            "результаты частей будут объединены. В findings добавляй только дефекты, видимые в этой части, "
            "и не пиши находки о том, что чего-то не хватает: ты видишь только часть документа.\n"
        )

    return f"""Проанализируй корпоративный документ по чек-листу.

Критерии:
{json.dumps(CRITERIA, ensure_ascii=False)}

Для каждого критерия заполни items. Оценка score: число от 0.0 до 1.0
(green: от 0.8, yellow: от 0.4 до 0.79, red: ниже 0.4).
{note}
Если критерий не найден в документе, ставь status red, score 0.0, evidence пустая строка,
recommendation "Критерий не найден в документе".
Если поле не указано в тексте, оставь его пустым, не пиши «не указано».

Если найдены проблемы, добавь findings. Находки о нечитаемых словах и искажённом тексте
относи к formatting_defect.

Документ:
{part}
"""


def merge(results):
    canonical = {norm(c): c for c in CRITERIA}
    best, findings, seen = {}, [], set()

    for result in results:
        for item in result.get("items") or []:
            if not isinstance(item, dict):
                continue
            key = norm(item.get("criterion"))
            if key not in canonical:
                continue
            status = to_text(item.get("status")).lower()
            status = status if status in STATUS_RANK else "red"
            candidate = {
                "criterion": canonical[key], "status": status,
                "score": normalize_score(item.get("score")),
                "evidence": to_text(item.get("evidence")),
                "recommendation": to_text(item.get("recommendation")),
            }
            rank = (STATUS_RANK[status], candidate["score"], bool(candidate["evidence"]))
            if key not in best or rank > best[key][0]:
                best[key] = (rank, candidate)

        for finding in result.get("findings") or []:
            if not isinstance(finding, dict):
                continue
            title, ftype = to_text(finding.get("title")), to_text(finding.get("finding_type"))
            if not title or ftype not in FINDING_TYPES or (ftype, norm(title)) in seen:
                continue
            seen.add((ftype, norm(title)))
            severity = to_text(finding.get("severity"))
            findings.append({
                "finding_type": ftype,
                "severity": severity if severity in SEVERITIES else "medium",
                "priority": to_int(finding.get("priority")),
                "title": title,
                "description": to_text(finding.get("description")),
                "evidence": to_text(finding.get("evidence")),
                "recommendation": to_text(finding.get("recommendation")),
            })

    items = []
    for criterion in CRITERIA:
        key = norm(criterion)
        items.append(best[key][1] if key in best else {
            "criterion": criterion, "status": "red", "score": 0.0, "evidence": "",
            "recommendation": "Критерий не найден в документе",
        })

    return items, findings


def analyze_part(part, index, total):
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            result = chat_json(build_prompt(part, index, total), SCHEMA)
        except Exception as exc:
            print(f"  ошибка LLM в части {index}/{total}, попытка {attempt}: {exc}")
            continue
        if result and isinstance(result.get("items"), list):
            return result
        print(f"  пустой ответ в части {index}/{total}, попытка {attempt}")
    return None


def analyze_document(document):
    text = document.markdown or ""
    if not text.strip():
        print(f"Пропущен (нет текста): {document.file_name}")
        return

    parts = split_text(text, max_context_chars(settings.OLLAMA_NUM_CTX))
    results = []

    for index, part in enumerate(parts, start=1):
        result = analyze_part(part, index, len(parts))
        if result is None:
            print(f"  часть {index}/{len(parts)} не обработана, старые данные сохранены")
            return
        results.append(result)

    items, findings = merge(results)

    ChecklistItem.query.filter_by(document_id=document.id).delete()
    Finding.query.filter_by(document_id=document.id).delete()

    for item in items:
        db.session.add(ChecklistItem(document_id=document.id, **item))
    for finding in findings:
        db.session.add(Finding(document_id=document.id, **finding))

    document.analyzed_at = datetime.now()
    print(f"Чек-лист сохранён: {document.file_name} (находок: {len(findings)})")


def analyze_all(app):
    with app.app_context():
        for document in Document.query.order_by(Document.id).all():
            print(f"Анализ: {document.file_name}")
            try:
                analyze_document(document)
                db.session.commit()
            except Exception as exc:
                db.session.rollback()
                print(f"Ошибка при анализе {document.file_name}: {exc}")


if __name__ == "__main__":
    from app.web.app import create_app

    analyze_all(create_app())
