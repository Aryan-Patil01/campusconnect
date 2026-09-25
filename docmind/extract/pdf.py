"""
docmind/extract/pdf.py
----------------------
Text extractor for PDF files (§6.2).

Uses *pypdf* (listed in requirements.txt).

Only the first ``config.MAX_PAGES_EXTRACT`` pages are processed so a
worker is never tied up by a huge document (§6.2 note).

Scanned PDFs have no text layer; pypdf returns empty strings for those
pages.  When the accumulated text across all pages is blank (or only
whitespace) we raise ``ExtractionError`` — the worker then marks the
job ``metadata_only`` so the resource is still findable via title,
tags and description.
"""

from __future__ import annotations

import pathlib

import pypdf

import config
from docmind.extract import ExtractionError


def extract(file_path: str | pathlib.Path) -> str:
    """
    Extract plain text from a PDF file.

    Parameters
    ----------
    file_path:
        Path to a PDF file on disk.

    Returns
    -------
    str
        Concatenated text from up to ``config.MAX_PAGES_EXTRACT`` pages,
        pages joined by a newline.

    Raises
    ------
    ExtractionError
        If the PDF is readable but yields no usable text (e.g. scanned).
    pypdf.errors.PdfReadError
        If the file is encrypted, corrupted, or not a valid PDF.
    OSError
        If the file cannot be opened.
    """
    file_path = pathlib.Path(file_path)

    reader = pypdf.PdfReader(str(file_path))

    pages_to_read = min(len(reader.pages), config.MAX_PAGES_EXTRACT)

    parts: list[str] = []
    for i in range(pages_to_read):
        page_text = reader.pages[i].extract_text() or ""
        parts.append(page_text)

    text = "\n".join(parts)

    if not text.strip():
        raise ExtractionError(
            f"PDF '{file_path.name}' produced no extractable text "
            f"(likely a scanned document). Mark as metadata_only."
        )

    return text
