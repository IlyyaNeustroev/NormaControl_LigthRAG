import math
import re


MATCH_THRESHOLD = 0.6
STRONG_MATCH = 0.85
NUMBER_SHARE = 0.8
SOURCE_THRESHOLD = 0.6
EMPTY_SOURCES = {"", "unknown source", "no file path"}


def _norm(value) -> str:
    return re.sub(r"[\W_]+", " ", str(value or "").lower().replace("ё", "е")).strip()


def stems(text: str) -> set:
    words = re.findall(r"[0-9a-zа-я]+", _norm(text))
    return {w[:5] for w in words if len(w) >= 3 or w.isdigit()}


def numbers(text: str) -> set:
    return set(re.findall(r"\d+", _norm(text)))


def shingles(text: str, n: int = 5) -> set:
    compact = _norm(text).replace(" ", "")
    return {compact[i:i + n] for i in range(len(compact) - n + 1)}


def overlap(fragment: str, chunk_text: str) -> float:
    """Доля фрагмента, найденная в чанке. Устойчива к ошибкам OCR и мелким различиям чисел."""
    frag = stems(fragment)
    if not frag:
        return 0.0

    nums = numbers(fragment)
    if nums and len(nums & numbers(chunk_text)) / len(nums) < NUMBER_SHARE:
        return 0.0

    by_words = len(frag & stems(chunk_text)) / len(frag)
    grams = shingles(fragment)
    by_chars = len(grams & shingles(chunk_text)) / len(grams) if grams else 0.0
    return max(by_words, by_chars)


def name_similarity(a: str, b: str) -> float:
    sa, sb = stems(a), stems(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def source_matches(evidence: dict, source: str) -> bool:
    if _norm(source) in EMPTY_SOURCES:
        return True
    if evidence.get("extraction") == "file_metadata":
        return name_similarity(evidence["document_name"], re.sub(r"\.pdf$", "", source, flags=re.I)) >= 0.8
    return name_similarity(evidence["document_name"], re.sub(r"\.pdf$", "", source, flags=re.I)) >= SOURCE_THRESHOLD


def chunk_score(evidence: dict, chunk: dict) -> tuple:
    """Возвращает (совпал_источник, перекрытие_текста)."""
    source_ok = source_matches(evidence, chunk.get("source", ""))
    if evidence.get("extraction") == "file_metadata":
        return source_ok, 1.0 if source_ok and chunk.get("source") else 0.0
    return source_ok, overlap(evidence["fragment"], chunk.get("text", ""))


def chunk_matches(evidence: dict, chunk: dict, threshold: float = MATCH_THRESHOLD) -> bool:
    source_ok, score = chunk_score(evidence, chunk)
    if evidence.get("extraction") == "file_metadata":
        return source_ok and score > 0
    return score >= STRONG_MATCH or (source_ok and score >= threshold)


def retrieval_metrics(evidence: list, chunks: list, k: int = 5, threshold: float = MATCH_THRESHOLD) -> dict:
    chunks = chunks[:k]
    found, doc_found, grades, flags = set(), set(), [], []

    for chunk in chunks:
        matched, best, any_source = [], 0.0, False
        for e in evidence:
            source_ok, score = chunk_score(e, chunk)
            best = max(best, score)
            any_source = any_source or source_ok
            if source_ok:
                doc_found.add(e["id"])
            if chunk_matches(e, chunk, threshold):
                matched.append(e)

        grade = max((e["grade"] for e in matched), default=0)
        grades.append(grade)
        flags.append({
            "grade": grade, "evidence": [e["id"] for e in matched],
            "overlap": round(best, 2), "source_ok": any_source,
        })
        found.update(e["id"] for e in matched)

    first = next((i for i, g in enumerate(grades, start=1) if g > 0), None)
    dcg = sum((2 ** g - 1) / math.log2(i + 1) for i, g in enumerate(grades, start=1))
    ideal = sorted((e["grade"] for e in evidence), reverse=True)[:k]
    idcg = sum((2 ** g - 1) / math.log2(i + 1) for i, g in enumerate(ideal, start=1))
    relevant = sum(1 for g in grades if g > 0)
    cap = min(k, len(evidence)) or 1

    return {
        "recall": len(found) / len(evidence) if evidence else 0.0,
        "precision": relevant / k,
        "precision_norm": min(1.0, relevant / cap),
        "doc_recall": len(doc_found) / len(evidence) if evidence else 0.0,
        "mrr": 1 / first if first else 0.0,
        "ndcg": dcg / idcg if idcg else 0.0,
        "hit": 1.0 if first else 0.0,
        "found_evidence": sorted(found),
        "chunk_flags": flags,
    }


def fact_coverage(question: dict, fact_results: list) -> float:
    weights = {"present": 1.0, "partial": 0.5}
    status = {r.get("fact_id"): str(r.get("status", "")).lower() for r in fact_results if isinstance(r, dict)}
    facts = question["required_facts"]
    return sum(weights.get(status.get(f["id"], "missing"), 0.0) for f in facts) / len(facts) if facts else 0.0


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def summarize(rows: list) -> dict:
    summary = {
        f"{k}_at_5": mean([r["retrieval"].get(k) for r in rows if r.get("retrieval")])
        for k in ("recall", "precision", "precision_norm", "doc_recall", "mrr", "ndcg", "hit")
    }
    judged = [r["judge"] for r in rows if r.get("judge")]

    for key in ("correctness", "completeness", "faithfulness", "relevance"):
        summary[key] = mean([j.get(key) for j in judged])

    summary["fact_coverage"] = mean([j.get("fact_coverage") for j in judged])
    summary["unsupported_claims_total"] = sum(len(j.get("unsupported_claims") or []) for j in judged) if judged else None
    summary["unsupported_claims_avg"] = mean([len(j.get("unsupported_claims") or []) for j in judged])
    summary["abstention_accuracy"] = mean([j.get("abstention_accuracy") for j in judged])
    summary["questions"] = len(rows)
    summary["errors"] = sum(1 for r in rows if r.get("error"))
    return summary
