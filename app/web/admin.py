import copy
import hmac
import importlib.metadata
import os
import platform
import subprocess
import sys
import threading
import time
from datetime import datetime
from functools import wraps

import requests
from flask import Blueprint, Response, current_app, jsonify, render_template, request
from sqlalchemy import func, text
from sqlalchemy.orm.attributes import flag_modified

from app.config import ROOT, settings
from app.models import db, Document, PipelineRun

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

PIPELINE = [
    ("Распознавание PDF (OCR)", "app.ingestion.parse_documents"),
    ("Метаданные и связи документов", "app.extraction.extract_metadata"),
    ("Индексация LightRAG (граф знаний)", "app.indexing.build_index"),
    ("Чек-лист и находки", "app.analysis.checklist"),
    ("Процессы, RACI, календарь", "app.process.build_process"),
]

_lock = threading.Lock()
_thread = None


def admin_password():
    return settings.ADMIN_PASSWORD or db.engine.url.password


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        password = admin_password()

        if not password:
            if request.remote_addr not in ("127.0.0.1", "::1"):
                return Response("Админка закрыта: пароль не задан.", 403)
            return view(*args, **kwargs)

        auth = request.authorization
        ok = (
            auth is not None
            and hmac.compare_digest((auth.username or "").encode(), b"admin")
            and hmac.compare_digest((auth.password or "").encode(), password.encode())
        )
        if not ok:
            return Response("Требуется авторизация", 401, {"WWW-Authenticate": 'Basic realm="Admin"'})

        return view(*args, **kwargs)

    return wrapper


def is_running() -> bool:
    return bool(_thread and _thread.is_alive())


def fmt(value):
    return value.strftime("%Y-%m-%d %H:%M:%S") if isinstance(value, datetime) else None


def run_pipeline(app, run_id: int):
    with app.app_context():
        run = db.session.get(PipelineRun, run_id)
        steps = copy.deepcopy(run.steps)
        log = []
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        failed = False

        def flush():
            run.steps = copy.deepcopy(steps)
            flag_modified(run, "steps")
            run.log = "".join(log)[-150000:]
            db.session.commit()

        for step in steps:
            if failed:
                step["status"] = "skipped"
                continue

            step["status"] = "running"
            log.append(f"\n=== {step['title']} (python -m {step['module']}) ===\n")
            flush()
            started, last_flush = time.time(), time.time()

            try:
                proc = subprocess.Popen(
                    [sys.executable, "-m", step["module"]], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1,
                )
                for line in proc.stdout:
                    log.append(line)
                    if time.time() - last_flush > 3:
                        flush()
                        last_flush = time.time()
                proc.wait()
                code = proc.returncode
            except Exception as exc:
                log.append(f"Не удалось запустить шаг: {exc}\n")
                code = -1

            step["returncode"] = code
            step["seconds"] = round(time.time() - started, 1)
            step["status"] = "success" if code == 0 else "failed"
            failed = code != 0
            flush()

        run.status = "failed" if failed else "success"
        run.finished_at = datetime.now()
        flush()


def system_info() -> dict:
    info = {
        "llm": settings.OLLAMA_MODEL,
        "embedding": settings.EMBEDDING_MODEL,
        "ctx": f"{settings.OLLAMA_NUM_CTX} / {settings.OLLAMA_TEMPERATURE}",
        "python": platform.python_version(),
        "ollama": "недоступен",
        "postgres": "недоступен",
        "lightrag": "не установлен",
    }

    try:
        response = requests.get(f"{settings.OLLAMA_BASE_URL}/api/version", timeout=3)
        info["ollama"] = response.json().get("version", "?")
    except Exception:
        pass

    try:
        info["postgres"] = db.session.execute(text("SHOW server_version")).scalar()
    except Exception:
        db.session.rollback()

    try:
        info["lightrag"] = importlib.metadata.version("lightrag-hku")
    except Exception:
        pass

    return info


def run_to_dict(run: PipelineRun, with_log=False) -> dict:
    if run.status == "running" and not is_running():
        run.status = "interrupted"
        db.session.commit()

    data = {
        "id": run.id, "status": run.status, "started_at": fmt(run.started_at),
        "finished_at": fmt(run.finished_at), "steps": run.steps or [],
    }
    if with_log:
        data["log"] = (run.log or "")[-20000:]
    return data


@admin_bp.get("/")
@admin_required
def admin_page():
    documents = Document.query.order_by(Document.file_name).all()
    known = {d.file_name for d in documents}
    new_files = []

    if settings.RAW_DIR.exists():
        for path in sorted(settings.RAW_DIR.glob("*.pdf")):
            if path.name not in known:
                stat = path.stat()
                new_files.append({
                    "name": path.name, "size_kb": round(stat.st_size / 1024, 1),
                    "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                })

    history = [run_to_dict(r) for r in PipelineRun.query.order_by(PipelineRun.id.desc()).limit(20)]
    last = next((h for h in history if h["finished_at"]), None)

    return render_template(
        "admin.html", info=system_info(), documents=documents, new_files=new_files, history=history,
        last=last, last_update=db.session.query(func.max(Document.updated_at)).scalar(),
        raw_dir=str(settings.RAW_DIR),
    )


@admin_bp.post("/run")
@admin_required
def run():
    global _thread

    with _lock:
        if is_running():
            return jsonify({"error": "Пайплайн уже запущен"}), 409

        record = PipelineRun(
            status="running", log="",
            steps=[{"title": t, "module": m, "status": "pending", "returncode": None, "seconds": None}
                   for t, m in PIPELINE],
        )
        db.session.add(record)
        db.session.commit()

        _thread = threading.Thread(target=run_pipeline, args=(current_app._get_current_object(), record.id), daemon=True)
        _thread.start()

    return jsonify({"ok": True, "run_id": record.id})


@admin_bp.get("/run/<int:run_id>")
@admin_required
def run_detail(run_id: int):
    record = db.session.get(PipelineRun, run_id)
    if record is None:
        return jsonify({"error": "Запуск не найден"}), 404
    return jsonify(run_to_dict(record, with_log=True))


@admin_bp.get("/status")
@admin_required
def status():
    record = PipelineRun.query.order_by(PipelineRun.id.desc()).first()
    return jsonify(run_to_dict(record, with_log=True) if record else {"status": "idle", "steps": [], "log": ""})
