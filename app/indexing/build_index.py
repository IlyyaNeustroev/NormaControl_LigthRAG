import asyncio
from datetime import datetime

from app.models import db, Document
from app.rag.factory import create_rag, touch_stamp


async def index_documents(app):
    with app.app_context():
        todo = Document.query.filter(Document.indexed_at.is_(None)).order_by(Document.id).all()
        todo = [d for d in todo if d.markdown]

        if not todo:
            print("Новых документов для индексации нет")
            return

        print(f"К индексации: {len(todo)}")
        rag = await create_rag()

        try:
            for number, document in enumerate(todo, start=1):
                print(f"[{number}/{len(todo)}] LightRAG: {document.file_name}")
                new_id = f"doc-{document.file_hash[:16]}"

                if document.lightrag_doc_id and document.lightrag_doc_id != new_id:
                    try:
                        await rag.adelete_by_doc_id(document.lightrag_doc_id)
                    except Exception as exc:
                        print(f"  не удалось удалить старую версию: {exc}")

                try:
                    await rag.ainsert([document.markdown], ids=[new_id], file_paths=[document.file_name])
                except Exception as exc:
                    print(f"  ошибка индексации: {exc}")
                    continue

                ok = True
                try:
                    info = await rag.doc_status.get_by_id(new_id)
                    status = str((info or {}).get("status", "processed")).lower()
                    ok = status.endswith("processed")
                except Exception:
                    pass

                if not ok:
                    print(f"  документ не обработан до конца (статус {status}), будет повторная попытка")
                    continue

                document.lightrag_doc_id = new_id
                document.indexed_at = datetime.now()
                db.session.commit()
        finally:
            await rag.finalize_storages()
            touch_stamp()

        print("Индексация завершена")


if __name__ == "__main__":
    from app.web.app import create_app

    asyncio.run(index_documents(create_app()))
