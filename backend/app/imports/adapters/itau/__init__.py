"""Itaú PDF statement adapter."""

from app.imports.adapters.itau.parser import parse_itau_pdf, parse_itau_pdf_bytes

__all__ = ["parse_itau_pdf", "parse_itau_pdf_bytes"]
