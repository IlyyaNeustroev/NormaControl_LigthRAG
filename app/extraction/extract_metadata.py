import re
from datetime import date

import dateparser

from app.llm import chat_json
from app.models import db, Document, DocumentRelation

TITLE_MARKERS = [
    "карта процесса", "приказ", "распоряжение", "инструкция", "регламент",
    "положение", "стандарт", "политика", "методика", "чертеж",
]
DOC_TYPES = sorted(TITLE_MARKERS, key=len, reverse=True)

MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}

DOC_CODE_RE = re.compile(r"\b(?:КП|СТО|НД)\s*[-–]?\s*(\d+(?:[-–]\d+)?)\b", re.IGNORECASE)
CODE_RE = re.compile(r"\b([А-ЯA-Z]{2,5})\s?(\d{1,3})(?:\s?[-–—]\s?(\d{2,4}))?(?!\d)")
LATIN = str.maketrans("ABCEHKMOPTX", "АВСЕНКМОРТХ")

DATE_PATTERNS = [
    re.compile(
        r"""[«"]?\s*(?P<day>\d{1,2})\s*»?\s*[.\s]+(?P<month>\d{1,2}|[а-яё]+)[.\s]+(?P<year>\d{4})\s*г""",
        re.IGNORECASE | re.VERBOSE,
    ),
    re.compile(r"""(?P<day>\d{1,2})\s+(?P<month>[а-яё]+)\s+(?P<year>\d{4})\s*г""", re.IGNORECASE | re.VERBOSE),
]

INTRODUCED_RE = re.compile(
    r"""(?:ВВЕД[ЁЕ]Н|ВНЕДР[ЁЕ]Н|ВНЕДРЯЕТСЯ)[^\n]{0,300}?(?:от|с)\s*
        (?P<date>[«"]?\s*\d{1,2}\s*[»"]?\s*[.\s]+[а-яё\d]+\s*[.\s]+\d{4}\s*г?)""",
    re.IGNORECASE | re.VERBOSE,
)

APPROVAL_DATE_RE = re.compile(
    r"""УТВЕРЖДАЮ[\s\S]{0,800}?[«"]?\s*(?P<day>\d{1,2})\s*[»"]?\s*[.\s]+
        (?P<month>\d{1,2}|[а-яё]+)[.\s]+(?P<year>\d{4})\s*г""",
    re.IGNORECASE | re.VERBOSE,
)

REPLACES_RE = re.compile(
    r"""(?:ВВЕД[ЁЕ]Н|ВНЕДР[ЁЕ]Н|ВНЕДРЯЕТСЯ)[^\n]{0,300}?взамен\s+(?P<target>[^\n.;]+)""",
    re.IGNORECASE | re.VERBOSE,
)

OWNER_SCHEMA = {
    "type": "object",
    "properties": {"owner": {"type": "string"}, "approving_order": {"type": "string"}},
    "required": ["owner", "approving_order"],
}


def format_code(match) -> str:
    return f"{match.group(0).split()[0].upper()} {match.group(1)}"


def title_from_file(file_name):
    stem = file_name.rsplit(".", 1)[0]
    if not DOC_CODE_RE.search(stem):
        return None
    return re.sub(r"\s*изм\.?\s*\d+.*$", "", stem, flags=re.IGNORECASE).strip(" _.") or None


def extract_title(text):
    for line in text.splitlines()[:60]:
        clean = line.strip().lstrip("#").strip()
        if len(clean) > 10 and any(clean.lower().startswith(t) for t in TITLE_MARKERS):
            return clean
    return None


def extract_document_type(text):
    for line in text.splitlines()[:40]:
        clean = line.strip().lstrip("#").strip().lower()
        for doc_type in DOC_TYPES:
            if clean == doc_type or clean.startswith(doc_type + " "):
                return doc_type
    return None


def extract_code(text):
    match = DOC_CODE_RE.search(text[:8000])
    return format_code(match) if match else None


def normalize_date(day, month, year):
    try:
        month = int(month) if str(month).isdigit() else MONTHS.get(str(month).lower().strip(" ."))
        return date(int(year), month, int(day)) if month else None
    except (ValueError, TypeError):
        return None


def parse_date_string(value):
    for pattern in DATE_PATTERNS:
        match = pattern.search(value.strip())
        if match:
            parsed = normalize_date(match.group("day"), match.group("month"), match.group("year"))
            if parsed:
                return parsed
    return None


def extract_date(text):
    introduced = INTRODUCED_RE.search(text[:15000])
    if introduced:
        parsed = parse_date_string(introduced.group("date"))
        if parsed:
            return parsed

    approval = APPROVAL_DATE_RE.search(text[:5000])
    if approval:
        return normalize_date(approval.group("day"), approval.group("month"), approval.group("year"))

    return None


def extract_replaces(text):
    results = []

    for match in REPLACES_RE.finditer(text[:15000]):
        target = match.group("target").strip()
        code = DOC_CODE_RE.search(target)
        results.append(format_code(code) if code else target)

    return results


def enrich_with_llm(document, text):
    prompt = (
        "Из начала документа извлеки: owner — владелец процесса или документа (должность), "
        "approving_order — приказ о вводе в действие (номер и дата). "
        "Если сведений нет, верни пустую строку.\n\nТекст:\n" + text[:6000]
    )

    try:
        data = chat_json(prompt, OWNER_SCHEMA)
    except Exception as exc:
        print(f"  LLM не сработал: {exc}")
        return

    document.owner = document.owner or (data.get("owner") or "").strip() or None
    document.approving_order = document.approving_order or (data.get("approving_order") or "").strip() or None


def mark_replaced_documents():
    documents = Document.query.all()

    for document in documents:
        if document.status == "утратил силу":
            document.status = "действует"

    by_code = {}
    for document in documents:
        if document.code:
            by_code.setdefault(document.code, []).append(document)

    for relation in DocumentRelation.query.filter_by(relation_type="REPLACES").all():
        targets = [t for t in by_code.get(relation.evidence, []) if t.id != relation.source_document_id]

        if not targets:
            relation.target_document_id = None
            continue

        for target in targets:
            target.status = "утратил силу"

        relation.target_document_id = targets[0].id

    db.session.commit()


def key_of(match):
    prefix, number, year = match.groups()
    return prefix.upper().translate(LATIN), int(number), (year[-2:] if year else None)


def build_references():
    documents = Document.query.all()
    exact, no_year = {}, {}

    for document in documents:
        match = CODE_RE.search(document.code or "")
        if match:
            prefix, number, year = key_of(match)
            exact[(prefix, number, year)] = document
            no_year.setdefault((prefix, number), []).append(document)

    DocumentRelation.query.filter_by(relation_type="REFERENCES").delete()
    created = 0

    for source in documents:
        text = source.markdown or ""
        seen = set()

        for match in CODE_RE.finditer(text):
            prefix, number, year = key_of(match)
            target, confidence = None, 0.9

            if year:
                target = exact.get((prefix, number, year))
            elif len(no_year.get((prefix, number), [])) == 1:
                target, confidence = no_year[(prefix, number)][0], 0.7

            if target is None or target.id == source.id or target.id in seen:
                continue

            seen.add(target.id)
            snippet = re.sub(r"\s+", " ", text[max(0, match.start() - 120): match.end() + 120]).strip()
            db.session.add(DocumentRelation(
                source_document_id=source.id, target_document_id=target.id,
                relation_type="REFERENCES", evidence=snippet, confidence=confidence,
            ))
            created += 1

    db.session.commit()
    print(f"Связей-ссылок между документами: {created}")


def extract_all(app, use_llm=True):
    with app.app_context():
        for document in Document.query.order_by(Document.id).all():
            text = document.markdown or ""

            document.title = (
                document.title or title_from_file(document.file_name)
                or extract_title(text) or document.file_name.rsplit(".", 1)[0]
            )
            document.document_type = document.document_type or extract_document_type(text)
            document.code = document.code or extract_code(document.file_name) or extract_code(text)
            document.effective_date = document.effective_date or extract_date(text)

            DocumentRelation.query.filter_by(source_document_id=document.id, relation_type="REPLACES").delete()
            for code in extract_replaces(text):
                db.session.add(DocumentRelation(
                    source_document_id=document.id, relation_type="REPLACES", evidence=code, confidence=0.9,
                ))

            if use_llm and not (document.owner and document.approving_order):
                enrich_with_llm(document, text)

            db.session.commit()
            print(f"Метаданные: {document.file_name} → {document.code}, {document.effective_date}")

        mark_replaced_documents()
        build_references()


if __name__ == "__main__":
    from app.web.app import create_app

    extract_all(create_app())
