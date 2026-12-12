import hashlib
import re

from app.config import settings
from app.models import db, Document


def file_hash(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def clean(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"-\n(?=[а-яё])", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def ocr_page(page) -> str:
    import pytesseract
    from PIL import Image

    if settings.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD

    pix = page.get_pixmap(dpi=settings.OCR_DPI)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return pytesseract.image_to_string(image, lang=settings.OCR_LANG)


def extract_pdf(path):
    import fitz

    chunks, ocr_pages = [], 0

    with fitz.open(path) as pdf:
        total = len(pdf)

        for number, page in enumerate(pdf, start=1):
            text = page.get_text().strip()

            if len(text) < settings.OCR_MIN_CHARS:
                text = ocr_page(page)
                ocr_pages += 1

            chunks.append(f"## Страница {number}\n\n{clean(text)}")

    return "\n\n".join(chunks), total, ocr_pages


def parse_all(app):
    with app.app_context():
        settings.RAW_DIR.mkdir(parents=True, exist_ok=True)
        files = sorted(settings.RAW_DIR.glob("*.pdf"))

        if not files:
            print(f"В {settings.RAW_DIR} нет PDF-файлов")
            return

        for path in files:
            digest = file_hash(path)
            document = Document.query.filter_by(file_name=path.name).first()

            if document and document.file_hash == digest and document.markdown:
                print(f"Без изменений: {path.name}")
                continue

            print(f"Распознавание: {path.name}")

            try:
                text, pages, ocr_pages = extract_pdf(path)
            except Exception as exc:
                print(f"Ошибка при чтении {path.name}: {exc}")
                continue

            if document is None:
                document = Document(file_name=path.name)
                db.session.add(document)

            document.file_path = str(path)
            document.file_hash = digest
            document.markdown = text
            document.pages = pages
            document.ocr_pages = ocr_pages
            document.indexed_at = None
            document.analyzed_at = None
            db.session.commit()
            print(f"  страниц: {pages}, из них распознано OCR: {ocr_pages}, символов: {len(text)}")

        print("Готово")


if __name__ == "__main__":
    from app.web.app import create_app

    parse_all(create_app())
