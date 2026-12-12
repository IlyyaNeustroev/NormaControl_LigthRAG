import re

PLACEHOLDERS = {"пустая строка", "не указано", "не указан", "не указана", "null", "none", "n/a", "-", "—"}


def to_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(t for t in (to_text(v) for v in value) if t)
    text = str(value).strip()
    return "" if text.lower() in PLACEHOLDERS else text


def norm(value) -> str:
    return re.sub(r"[\W_]+", " ", to_text(value).lower().replace("ё", "е")).strip()


def max_context_chars(num_ctx: int, reserve_tokens: int = 3500, chars_per_token: float = 2.5) -> int:
    return max(2000, int((num_ctx - reserve_tokens) * chars_per_token))


def split_text(text: str, max_chars: int) -> list:
    parts, current = [], ""

    for paragraph in re.split(r"\n\s*\n", text):
        while len(paragraph) > max_chars:
            if current:
                parts.append(current)
                current = ""
            parts.append(paragraph[:max_chars])
            paragraph = paragraph[max_chars:]

        if current and len(current) + len(paragraph) + 2 > max_chars:
            parts.append(current)
            current = ""

        current = f"{current}\n\n{paragraph}" if current else paragraph

    if current.strip():
        parts.append(current)

    return parts or [text]


def to_float(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def to_int(value, default=3) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
