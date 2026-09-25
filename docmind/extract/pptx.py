"""
docmind/extract/pptx.py
-----------------------
Text extractor for PPTX files (§6.2).

Uses *python-pptx* (listed in requirements.txt).

Only the first ``config.MAX_PAGES_EXTRACT`` slides are processed so a
worker is never tied up by a huge deck (§6.2 note).

Text is gathered from every text-frame in every shape on each slide,
which covers titles, body text boxes and notes.

Legacy `.ppt` files are **not** supported and will be rejected at
upload-validation time before this module is ever reached.
"""

from __future__ import annotations

import pathlib

from pptx import Presentation

import config
from docmind.extract import ExtractionError


def extract(file_path: str | pathlib.Path) -> str:
    """
    Extract plain text from a PPTX file.

    Parameters
    ----------
    file_path:
        Path to a ``.pptx`` file on disk.

    Returns
    -------
    str
        Text from up to ``config.MAX_PAGES_EXTRACT`` slides, slides
        separated by a blank line.

    Raises
    ------
    ExtractionError
        If the presentation is readable but yields no usable text.
    pptx.exc.PackageNotFoundError / zipfile.BadZipFile
        If the file is corrupted or not a valid PPTX.
    OSError
        If the file cannot be opened.
    """
    file_path = pathlib.Path(file_path)

    prs = Presentation(str(file_path))

    slides_to_read = min(len(prs.slides), config.MAX_PAGES_EXTRACT)

    slide_texts: list[str] = []
    for slide in prs.slides[:slides_to_read]:
        shape_parts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    line = para.text.strip()
                    if line:
                        shape_parts.append(line)
        if shape_parts:
            slide_texts.append("\n".join(shape_parts))

    text = "\n\n".join(slide_texts)

    if not text.strip():
        raise ExtractionError(
            f"PPTX '{file_path.name}' produced no extractable text "
            f"(image-only slides?). Mark as metadata_only."
        )

    return text
