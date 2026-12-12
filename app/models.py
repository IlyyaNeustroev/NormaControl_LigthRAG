from datetime import datetime

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def now():
    return datetime.now()


class Document(db.Model):
    __tablename__ = "documents"

    id = db.Column(db.Integer, primary_key=True)
    file_name = db.Column(db.String(512), unique=True, nullable=False)
    file_path = db.Column(db.Text)
    file_hash = db.Column(db.String(64), index=True)

    code = db.Column(db.String(128), index=True)
    title = db.Column(db.Text)
    document_type = db.Column(db.String(128))
    status = db.Column(db.String(64), default="действует")
    effective_date = db.Column(db.Date)
    owner = db.Column(db.Text)
    approving_order = db.Column(db.Text)

    markdown = db.Column(db.Text)
    pages = db.Column(db.Integer)
    ocr_pages = db.Column(db.Integer)

    lightrag_doc_id = db.Column(db.String(128))
    indexed_at = db.Column(db.DateTime)
    analyzed_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=now)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)


class DocumentRelation(db.Model):
    __tablename__ = "document_relations"

    id = db.Column(db.Integer, primary_key=True)
    source_document_id = db.Column(db.Integer, db.ForeignKey("documents.id"), index=True)
    target_document_id = db.Column(db.Integer, db.ForeignKey("documents.id"), index=True)
    relation_type = db.Column(db.String(32))
    evidence = db.Column(db.Text)
    confidence = db.Column(db.Float, default=0.5)


class ChecklistItem(db.Model):
    __tablename__ = "checklist_items"

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(db.Integer, db.ForeignKey("documents.id"), index=True)
    criterion = db.Column(db.String(256))
    status = db.Column(db.String(32))
    score = db.Column(db.Float)
    evidence = db.Column(db.Text)
    recommendation = db.Column(db.Text)


class Finding(db.Model):
    __tablename__ = "findings"

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(db.Integer, db.ForeignKey("documents.id"), index=True)
    finding_type = db.Column(db.String(64))
    severity = db.Column(db.String(32))
    priority = db.Column(db.Integer)
    title = db.Column(db.Text)
    description = db.Column(db.Text)
    evidence = db.Column(db.Text)
    recommendation = db.Column(db.Text)


class ProcessStep(db.Model):
    __tablename__ = "process_steps"

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(db.Integer, db.ForeignKey("documents.id"), index=True)
    process_name = db.Column(db.Text)
    step_order = db.Column(db.Integer)
    name = db.Column(db.Text)
    performer = db.Column(db.Text)
    input_data = db.Column(db.Text)
    output_data = db.Column(db.Text)
    system = db.Column(db.Text)


class RaciAssignment(db.Model):
    __tablename__ = "raci_assignments"

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(db.Integer, db.ForeignKey("documents.id"), index=True)
    process_name = db.Column(db.Text)
    activity = db.Column(db.Text)
    role = db.Column(db.Text)
    raci = db.Column(db.String(16))


class CalendarActivity(db.Model):
    __tablename__ = "calendar_activities"

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(db.Integer, db.ForeignKey("documents.id"), index=True)
    process_name = db.Column(db.Text)
    activity = db.Column(db.Text)
    owner = db.Column(db.Text)
    frequency = db.Column(db.Text)


class PipelineRun(db.Model):
    __tablename__ = "pipeline_runs"

    id = db.Column(db.Integer, primary_key=True)
    started_at = db.Column(db.DateTime, default=now)
    finished_at = db.Column(db.DateTime)
    status = db.Column(db.String(32), default="running")
    steps = db.Column(db.JSON)
    log = db.Column(db.Text)


class EvalRun(db.Model):
    __tablename__ = "eval_runs"

    id = db.Column(db.Integer, primary_key=True)
    config_id = db.Column(db.String(64), index=True)
    top_k = db.Column(db.Integer, default=5)
    use_judge = db.Column(db.Boolean, default=True)
    llm_model = db.Column(db.String(128))
    status = db.Column(db.String(32), default="running")
    progress = db.Column(db.Integer, default=0)
    total = db.Column(db.Integer, default=0)
    started_at = db.Column(db.DateTime, default=now)
    finished_at = db.Column(db.DateTime)
    summary = db.Column(db.JSON)
    error = db.Column(db.Text)


class EvalResult(db.Model):
    __tablename__ = "eval_results"

    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("eval_runs.id"), index=True)
    question_id = db.Column(db.String(16))
    answer = db.Column(db.Text)
    contexts = db.Column(db.JSON)
    retrieval = db.Column(db.JSON)
    judge = db.Column(db.JSON)
    error = db.Column(db.Text)
    seconds = db.Column(db.Float)
