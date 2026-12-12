from flask import Flask, jsonify, render_template, request

from app.analysis.checklist import CRITERIA
from app.config import settings
from app.models import (
    db, Document, DocumentRelation, ChecklistItem, Finding,
    ProcessStep, RaciAssignment, CalendarActivity,
)


def create_app():
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = settings.sqlalchemy_uri
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["JSON_AS_ASCII"] = False

    db.init_app(app)

    with app.app_context():
        db.create_all()

    @app.route("/")
    def index():
        documents = Document.query.order_by(Document.code, Document.title).all()
        return render_template("index.html", documents=documents)

    @app.route("/document/<int:document_id>")
    def document_card(document_id):
        document = Document.query.get_or_404(document_id)
        checklist = {i.criterion: i for i in ChecklistItem.query.filter_by(document_id=document_id)}
        findings = Finding.query.filter_by(document_id=document_id).order_by(Finding.priority).all()

        relations = DocumentRelation.query.filter(
            (DocumentRelation.source_document_id == document_id)
            | (DocumentRelation.target_document_id == document_id)
        ).all()
        docs = {d.id: d for d in Document.query.all()}

        replaces, replaced_by, references = [], [], []
        for r in relations:
            if r.relation_type == "REPLACES" and r.source_document_id == document_id:
                replaces.append((docs.get(r.target_document_id), r.evidence))
            elif r.relation_type == "REPLACES":
                replaced_by.append(docs.get(r.source_document_id))
            elif r.relation_type == "REFERENCES" and r.source_document_id == document_id:
                references.append(docs.get(r.target_document_id))

        return render_template(
            "document.html", document=document, criteria=CRITERIA, checklist=checklist, findings=findings,
            replaces=replaces, replaced_by=[d for d in replaced_by if d], references=[d for d in references if d],
        )

    @app.route("/process")
    def process_page():
        steps = ProcessStep.query.order_by(ProcessStep.process_name, ProcessStep.step_order).all()
        return render_template("process.html", steps=steps)

    @app.route("/raci")
    def raci_page():
        rows = RaciAssignment.query.order_by(RaciAssignment.process_name, RaciAssignment.id).all()
        return render_template("raci.html", rows=rows)

    @app.route("/calendar")
    def calendar_page():
        rows = CalendarActivity.query.order_by(CalendarActivity.process_name, CalendarActivity.id).all()
        return render_template("calendar.html", rows=rows)

    @app.post("/api/ask")
    def ask():
        from app.rag.service import service

        question = ((request.get_json(silent=True) or {}).get("question") or "").strip()
        if not question:
            return jsonify({"error": "Вопрос не задан"}), 400

        try:
            result = service.ask(question, top_k=5)
        except Exception as exc:
            return jsonify({"error": f"Ошибка RAG: {exc}"}), 500

        names = {c["file_name"] for c in result["chunks"] if c["file_name"]}
        documents = Document.query.filter(Document.file_name.in_(names)).all() if names else []

        return jsonify({
            "answer": result["answer"],
            "sources": [
                {"id": d.id, "code": d.code, "title": d.title, "status": d.status} for d in documents
            ],
        })

    from app.web.admin import admin_bp
    from app.web.eval_page import eval_bp

    app.register_blueprint(admin_bp)
    app.register_blueprint(eval_bp)

    return app


if __name__ == "__main__":
    create_app().run(debug=False, port=5000, threaded=True)
