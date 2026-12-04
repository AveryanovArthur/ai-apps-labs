"""Витяг тексту з завантажених файлів (.txt, .md, .docx). PDF навмисно не підтримується."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

from .errors import AppError

ALLOWED_EXTENSIONS = {".txt", ".md", ".markdown", ".docx"}
MAX_UPLOAD_BYTES = 512 * 1024  # 512 KiB
MAX_EXTRACT_CHARS = 8000


@dataclass
class ExtractedDocument:
    filename: str
    text: str
    chars: int
    truncated: bool


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _from_plain(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _from_docx(raw: bytes) -> str:
    try:
        from docx import Document  # python-docx
    except ImportError as exc:
        raise AppError(
            "validation",
            "Для .docx встановіть python-docx: pip install python-docx",
        ) from exc
    try:
        doc = Document(io.BytesIO(raw))
    except Exception as exc:
        raise AppError("validation", "Не вдалося прочитати .docx — файл пошкоджений або не Word.") from exc
    parts: list[str] = []
    for p in doc.paragraphs:
        t = (p.text or "").strip()
        if t:
            parts.append(t)
    for table in doc.tables:
        for row in table.rows:
            cells = [(c.text or "").strip() for c in row.cells]
            line = " | ".join(c for c in cells if c)
            if line:
                parts.append(line)
    return "\n".join(parts)


def extract_document(filename: str, raw: bytes) -> ExtractedDocument:
    if not filename or not filename.strip():
        raise AppError("validation", "Немає імені файлу.")
    name = filename.strip()
    lower = name.lower()
    ext = ""
    if "." in lower:
        ext = "." + lower.rsplit(".", 1)[-1]

    if ext not in ALLOWED_EXTENSIONS:
        raise AppError(
            "validation",
            f"Дозволені лише {', '.join(sorted(ALLOWED_EXTENSIONS))}. PDF не підтримується в цій версії.",
        )
    if len(raw) == 0:
        raise AppError("validation", "Файл порожній.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise AppError(
            "validation",
            f"Файл завеликий (макс. {MAX_UPLOAD_BYTES // 1024} КБ).",
        )

    if ext == ".docx":
        text = _from_docx(raw)
    else:
        text = _from_plain(raw)

    text = _normalize(text)
    if not text:
        raise AppError("validation", "У файлі немає тексту, який можна витягти.")

    truncated = False
    if len(text) > MAX_EXTRACT_CHARS:
        text = text[:MAX_EXTRACT_CHARS]
        truncated = True

    return ExtractedDocument(filename=name, text=text, chars=len(text), truncated=truncated)