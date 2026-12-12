from app.config import settings
from app.llm import chat_json
from app.models import db, Document, ProcessStep, RaciAssignment, CalendarActivity
from app.utils import max_context_chars, norm, split_text, to_text

RACI_VALUES = {"R", "A", "C", "I"}

SCHEMA = {
    "type": "object",
    "properties": {
        "process_name": {"type": "string"},
        "steps": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "performer": {"type": "string"},
            "input_data": {"type": "string"}, "output_data": {"type": "string"},
            "system": {"type": "string"},
        }, "required": ["name", "performer", "input_data", "output_data", "system"]}},
        "raci": {"type": "array", "items": {"type": "object", "properties": {
            "activity": {"type": "string"}, "role": {"type": "string"},
            "raci": {"type": "string", "enum": ["R", "A", "C", "I"]},
        }, "required": ["activity", "role", "raci"]}},
        "calendar": {"type": "array", "items": {"type": "object", "properties": {
            "activity": {"type": "string"}, "owner": {"type": "string"}, "frequency": {"type": "string"},
        }, "required": ["activity", "owner", "frequency"]}},
    },
    "required": ["process_name", "steps", "raci", "calendar"],
}

PROMPT = """Извлеки из документа модель бизнес-процесса.

Правила:
1. Используй только информацию, которая прямо есть в тексте.
2. Не придумывай шаги, роли и сроки, которых нет в тексте. Но сроки и периодичность, прямо названные в тексте, обязательно извлекай.
3. Если поле не указано в тексте, оставь его пустым. Не пиши слова «не указано» или «пустая строка».
4. Шаги перечисляй в порядке выполнения.
5. В поле raci допустимы только R, A, C, I.
6. Если в документе нет процесса, верни пустые списки.
7. Не включай сведения из раздела «Предисловие»: кто разработал документ, когда и каким приказом он введён,
   периодическую проверку, изменения и согласование.
8. Если текст нечитаем или искажён, пропускай такие фрагменты.
9. calendar — действия со сроком или периодичностью: «до 25 числа», «ежемесячно», «в течение 20 рабочих дней», «не реже одного раза в месяц», «каждые 6 месяцев». activity — что нужно сделать, owner — кто делает, frequency — срок или периодичность так, как они названы в тексте. Если в тексте есть такие сроки, не оставляй calendar пустым.
{note}
Документ:
{text}
"""


def merge(document, results):
    name, steps, raci, calendar = "", [], [], []
    seen_s, seen_r, seen_c = set(), set(), set()

    for data in results:
        name = name or to_text(data.get("process_name"))

        for step in data.get("steps") or []:
            if not isinstance(step, dict) or not to_text(step.get("name")):
                continue
            key = norm(step.get("name"))
            if key not in seen_s:
                seen_s.add(key)
                steps.append(step)

        for item in data.get("raci") or []:
            if not isinstance(item, dict):
                continue
            value = to_text(item.get("raci")).upper()
            activity, role = to_text(item.get("activity")), to_text(item.get("role"))
            key = (norm(activity), norm(role), value)
            if value in RACI_VALUES and activity and role and key not in seen_r:
                seen_r.add(key)
                raci.append({"activity": activity, "role": role, "raci": value})

        for item in data.get("calendar") or []:
            if not isinstance(item, dict) or not to_text(item.get("activity")):
                continue
            key = (norm(item.get("activity")), norm(item.get("owner")), norm(item.get("frequency")))
            if key not in seen_c:
                seen_c.add(key)
                calendar.append(item)

    return {"process_name": name or document.title or "Неизвестный процесс",
            "steps": steps, "raci": raci, "calendar": calendar}


def build_model(document):
    text = document.markdown or ""
    if not text.strip():
        return None

    parts = split_text(text, max_context_chars(settings.OLLAMA_NUM_CTX))
    results = []

    for index, part in enumerate(parts, start=1):
        note = f"\nЭто часть {index} из {len(parts)} документа. Извлекай данные только из этой части.\n" if len(parts) > 1 else ""
        try:
            data = chat_json(PROMPT.format(note=note, text=part), SCHEMA)
        except Exception as exc:
            print(f"  ошибка LLM в части {index}/{len(parts)}: {exc}")
            continue
        if data:
            results.append(data)

    if not results:
        return None

    merged = merge(document, results)
    return merged if (merged["steps"] or merged["raci"] or merged["calendar"]) else None


def save(document, model):
    for table in (ProcessStep, RaciAssignment, CalendarActivity):
        table.query.filter_by(document_id=document.id).delete()

    name = model["process_name"]

    for order, step in enumerate(model["steps"], start=1):
        db.session.add(ProcessStep(
            document_id=document.id, process_name=name, step_order=order,
            name=to_text(step.get("name")), performer=to_text(step.get("performer")),
            input_data=to_text(step.get("input_data")), output_data=to_text(step.get("output_data")),
            system=to_text(step.get("system")),
        ))

    for item in model["raci"]:
        db.session.add(RaciAssignment(document_id=document.id, process_name=name, **item))

    for item in model["calendar"]:
        db.session.add(CalendarActivity(
            document_id=document.id, process_name=name, activity=to_text(item.get("activity")),
            owner=to_text(item.get("owner")), frequency=to_text(item.get("frequency")),
        ))


def build_all(app):
    with app.app_context():
        for document in Document.query.order_by(Document.id).all():
            print(f"Процесс: {document.file_name}")
            try:
                model = build_model(document)
                if not model:
                    print("  процесс не найден")
                    continue
                save(document, model)
                db.session.commit()
                print(f"  шагов: {len(model['steps'])}, RACI: {len(model['raci'])}, календарь: {len(model['calendar'])}")
            except Exception as exc:
                db.session.rollback()
                print(f"  ошибка: {exc}")


if __name__ == "__main__":
    from app.web.app import create_app

    build_all(create_app())
