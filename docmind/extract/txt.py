"""
docmind/extract/txt.py
----------------------
Text extractor for plain-text files (§6.2).

Handles ``.txt`` and ``.md`` (Markdown) files.  The raw content is
returned as-is after decoding.  We attempt UTF-8 first, then fall back
to latin-1 (which never raises a decode error) to handle the widest
range of real-world files without crashing.

There is no page cap here: text files are almost always small, and the
upload size limit (20 MB) is enforced by ``docmind.storage.validate_upload``
before the worker ever calls this extractor.
"""

from __future__ import annotations

import pathlib

from docmind.extract import ExtractionError


def extract(file_path: str | pathlib.Path) -> str:
    """
    Read and return the text content of a ``.txt`` or ``.md`` file.

    Parameters
    ----------
    file_path:
        Path to the text file on disk.

    Returns
    -------
    str
        The full decoded text content.

    Raises
    ------
    ExtractionError
        If the file decodes successfully but contains only whitespace.
    OSError
        If the file cannot be opened or read.
    """
    file_path = pathlib.Path(file_path)

    try:
        text = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = file_path.read_text(encoding="latin-1")

    if not text.strip():
        raise ExtractionError(
            f"Text file '{file_path.name}' is empty or contains only "
            f"whitespace. Mark as metadata_only."
        )

    return text
