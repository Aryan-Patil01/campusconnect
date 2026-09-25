"""
docmind/extract/docx.py
-----------------------
Text extractor for DOCX files (§6.2).

Uses *python-docx* (listed in requirements.txt).

Only the first ``config.MAX_PAGES_EXTRACT`` paragraphs that contribute
visible text are gathered.  DOCX files have no strict "page" concept
at the library level, so the page cap is applied as a paragraph cap:
we stop after accumulating text from 100 paragraphs that are non-empty,
which matches the spirit of the §6.2 limit (preventing a worker from
being stuck on a huge document).

Legacy `.doc` files are **not** supported and will raise ``ValueError``
at the caller's upload-validation step before this module is ever reached.
"""

from __future__ import annotations

import pathlib

import docx as python_docx

import config
from docmind.extract import ExtractionError


def extract(file_path: str | pathlib.Path) -> str:
    """
    Extract plain text from a DOCX file.

    Parameters
    ----------
    file_path:
        Path to a ``.docx`` file on disk.

    Returns
    -------
    str
        Text from up to ``config.MAX_PAGES_EXTRACT`` non-empty paragraphs,
        joined by newlines.

    Raises
    ------
    ExtractionError
        If the document is readable but contains no usable text.
    docx.oxml.exceptions.InvalidXmlError / zipfile.BadZipFile
        If the file is corrupted or not a valid DOCX.
    OSError
        If the file cannot be opened.
    """
    file_path = pathlib.Path(file_path)

    document = python_docx.Document(str(file_path))

    parts: list[str] = []
    para_cap = config.MAX_PAGES_EXTRACT  # one "page" ≈ one paragraph block

    for para in document.paragraphs:
        stripped = para.text.strip()
        if stripped:
            parts.append(stripped)
            if len(parts) >= para_cap:
                break

    text = "\n".join(parts)

    if not text.strip():
        raise ExtractionError(
            f"DOCX '{file_path.name}' produced no extractable text. "
            f"Mark as metadata_only."
        )

    return text
