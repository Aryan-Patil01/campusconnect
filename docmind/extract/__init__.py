# docmind/extract/__init__.py
"""
Per-format text extractors (§6.2).

Each sub-module exposes:

    extract(file_path: str | pathlib.Path) -> str

Raises ``ExtractionError`` (defined here) when the file is readable but
yields no usable text — the worker should mark the job ``metadata_only``.

Raises the underlying library exception (or built-in OSError / ValueError)
for truly unreadable / unsupported files so the worker can mark the job
``failed``.

Usage
-----
    from docmind.extract import ExtractionError
    from docmind.extract import pdf, docx, pptx, txt
"""


class ExtractionError(Exception):
    """
    Raised when a file is readable but produces no usable body text.
    The caller (worker) should catch this and mark the job ``metadata_only``
    rather than ``failed``.
    """
