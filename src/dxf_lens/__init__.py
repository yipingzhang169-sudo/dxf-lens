"""Inspect top-level entities and simple line geometry in text DXF drawings."""

from .inspector import DXFError, inspect_file

__version__ = "1.0.0"
__all__ = ["DXFError", "inspect_file"]
