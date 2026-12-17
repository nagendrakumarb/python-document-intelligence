"""Stable Python-callable facade for .NET CSnakes integration.

Keep this module free of HTTP dependencies. CSnakes callers invoke these
functions in-process; the functions delegate to the same core service used
by the CLI and optional REST adapter.
"""

# ruff: noqa: I001

import pathlib
import typing

from docintel.core import DocumentIntelligence


_service = DocumentIntelligence()


def extract_document(source_path: str) -> dict[str, typing.Any]:
    """Extract a document and return a JSON-compatible dictionary."""
    return _service.extract(pathlib.Path(source_path)).to_dict()


def supported_formats() -> list[str]:
    """Return currently registered file extensions."""
    return list(_service.supported_extensions)
