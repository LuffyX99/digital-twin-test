"""Bounded HTML/PDF extraction for cached documents in one 24-college batch.

Outputs are source-faithful text, sections, and tables. This module does not
generate infrastructure candidates, infer relationships, verify claims, fetch
URLs, access MongoDB, or change batch/college states.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import tempfile
import os
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from services.source_registry import SourceRecordError, SourceRegistry
from services.college_batch_state import InvalidTransition, require_campus_identity_review


EXTRACTOR_VERSION = "html_pdf_extractor_v1.0.0"
EXTRACTION_SCHEMA = "batch_extraction_observation_v1"
EXPECTED_BATCH_COLLEGES = 24
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_SOURCE_ID = re.compile(r"^src_[a-f0-9]{24}$")


class ExtractionError(RuntimeError):
    """Input/cache/extraction failure suitable for a per-source report."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ExtractionLimits:
    max_source_bytes: int = 12 * 1024 * 1024
    max_pdf_pages: int = 250
    max_page_text_chars: int = 250_000
    max_total_text_chars: int = 3_000_000
    max_html_sections: int = 2_000
    max_html_tables: int = 500
    max_table_rows_per_page: int = 2_000
    max_tables_per_page: int = 100

    def __post_init__(self):
        if any(value <= 0 for value in (
            self.max_source_bytes, self.max_pdf_pages, self.max_page_text_chars,
            self.max_total_text_chars, self.max_html_sections, self.max_html_tables,
            self.max_table_rows_per_page, self.max_tables_per_page,
        )):
            raise ValueError("All extraction limits must be positive.")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _safe_original_filename(source_url: str, content_type: str) -> str:
    path = urllib.parse.urlsplit(source_url).path
    raw_name = urllib.parse.unquote(Path(path.replace("\\", "/")).name)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("._")
    if not safe:
        safe = "document"
    if len(safe) > 160:
        safe = safe[-160:]
    suffix = ".pdf" if content_type == "application/pdf" else ".html"
    if Path(safe).suffix.lower() not in {".html", ".htm", ".xhtml", ".pdf"}:
        safe += suffix
    return safe


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def _explicit_pdf_table_headers(values: list[str]) -> bool:
    """Accept a PDF first row as headers only when multiple cells are clear labels."""
    if len(values) < 2 or any(not value.strip() for value in values):
        return False
    normalized = [re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip() for value in values]
    if len(set(normalized)) != len(normalized):
        return False
    label_pattern = re.compile(
        r"\b(building|block|floor|level|room|classroom|laboratory|laboratories|lab|labs|"
        r"department|category|type|equipment|instrument|device|asset|quantity|qty|"
        r"capacity|location|address|room number|room no|floor number|floor no)\b"
    )
    return sum(bool(label_pattern.search(value)) for value in normalized) >= 2


class _HTMLObservationParser(HTMLParser):
    """Tolerant parser retaining visible content structure without executing it."""

    _IGNORED_TAGS = frozenset({
        "script", "style", "noscript", "svg", "canvas", "iframe", "object",
        "embed", "nav", "template", "form", "input", "button",
    })
    _VOID_TAGS = frozenset({
        "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr",
    })
    _BLOCK_TAGS = frozenset({
        "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt",
        "figcaption", "figure", "footer", "header", "li", "main", "ol", "p",
        "pre", "section", "ul",
    })

    def __init__(self, limits: ExtractionLimits):
        super().__init__(convert_charrefs=True)
        self.limits = limits
        self.title = ""
        self.sections: list[dict[str, Any]] = []
        self.tables: list[dict[str, Any]] = []
        self.page_blocks: list[str] = []
        self.warnings: list[dict[str, str]] = []
        self.excluded_elements: dict[str, int] = {}
        self.heading_stack: list[tuple[int, str]] = []
        self.section_index: int | None = None
        self.block_parts: list[str] = []
        self.title_parts: list[str] = []
        self.title_open = False
        self.heading_capture: dict[str, Any] | None = None
        self.skip_stack: list[str] = []
        self.table_stack: list[dict[str, Any]] = []
        self.total_chars = 0
        self.truncated = False

    @property
    def current_table(self):
        return self.table_stack[-1] if self.table_stack else None

    def _heading_path(self) -> list[str]:
        return [heading for _, heading in self.heading_stack]

    def _warn(self, code: str, message: str) -> None:
        if not any(item["code"] == code for item in self.warnings):
            self.warnings.append({"code": code, "message": message})

    def _append_visible(self, value: str) -> None:
        if self.total_chars >= self.limits.max_total_text_chars:
            self.truncated = True
            return
        remaining = self.limits.max_total_text_chars - self.total_chars
        if len(value) > remaining:
            value = value[:remaining]
            self.truncated = True
        self.total_chars += len(value)
        if value:
            self.block_parts.append(value)

    def _flush_block(self) -> None:
        text = _clean_text("".join(self.block_parts))
        self.block_parts.clear()
        if not text:
            return
        self.page_blocks.append(text)
        if self.section_index is None:
            if self.sections:
                self.section_index = 0
            else:
                self.sections.append({
                    "section_id": "section-1",
                    "heading": "Document content",
                    "heading_level": 0,
                    "heading_path": [],
                    "text_blocks": [],
                })
                self.section_index = 0
        self.sections[self.section_index]["text_blocks"].append(text)

    def _finish_heading(self) -> None:
        if self.heading_capture is None:
            return
        heading = _clean_text("".join(self.heading_capture["parts"]))
        level = self.heading_capture["level"]
        self.heading_capture = None
        if not heading:
            return
        while self.heading_stack and self.heading_stack[-1][0] >= level:
            self.heading_stack.pop()
        self.heading_stack.append((level, heading))
        if len(self.sections) < self.limits.max_html_sections:
            self.sections.append({
                "section_id": f"section-{len(self.sections) + 1}",
                "heading": heading,
                "heading_level": level,
                "heading_path": self._heading_path(),
                "text_blocks": [],
            })
            self.section_index = len(self.sections) - 1
        else:
            self._warn("html_section_limit", "HTML section limit reached; later headings remain in text context only.")
        self.page_blocks.append(heading)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs_map = {key.lower(): value for key, value in attrs}
        if self.skip_stack:
            if tag not in self._VOID_TAGS:
                self.skip_stack.append(tag)
            return
        hidden = "hidden" in attrs_map or (attrs_map.get("aria-hidden") or "").lower() == "true"
        role = (attrs_map.get("role") or "").lower()
        if tag in self._IGNORED_TAGS or hidden or role == "navigation":
            self.skip_stack.append(tag)
            self.excluded_elements[tag] = self.excluded_elements.get(tag, 0) + 1
            self._flush_block()
            return
        if tag == "title":
            self.title_parts = []
            self.title_open = True
            return
        if re.fullmatch(r"h[1-6]", tag):
            self._flush_block()
            self._finish_heading()
            self.heading_capture = {"level": int(tag[1]), "parts": []}
            return
        if tag in self._BLOCK_TAGS or tag == "br":
            self._flush_block()
        if tag == "table":
            if len(self.tables) >= self.limits.max_html_tables:
                self._warn("html_table_limit", "HTML table count limit reached; later table structures were not captured.")
                self.skip_stack.append(tag)
                return
            table = {
                "table_id": f"html-table-{len(self.tables) + 1}",
                "caption": None,
                "heading_path": self._heading_path(),
                "rows": [],
                "source_label": None,
            }
            self.tables.append(table)
            self.table_stack.append(table)
        elif tag == "tr" and self.current_table is not None:
            if len(self.current_table["rows"]) < self.limits.max_table_rows_per_page:
                self.current_table["rows"].append({"row_number": len(self.current_table["rows"]) + 1, "cells": []})
            else:
                self._warn("html_table_row_limit", "HTML table row limit reached; later rows were omitted.")
        elif tag in {"td", "th"} and self.current_table is not None:
            row = self.current_table["rows"][-1] if self.current_table["rows"] else None
            if row is not None:
                self.current_table["_cell"] = {
                    "column_index": len(row["cells"]),
                    "text_parts": [],
                    "is_header": tag == "th",
                    "rowspan": _int_attr(attrs_map.get("rowspan"), 1),
                    "colspan": _int_attr(attrs_map.get("colspan"), 1),
                }
        elif tag == "caption" and self.current_table is not None:
            self.current_table["_caption_parts"] = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.skip_stack:
            if tag in self.skip_stack:
                while self.skip_stack:
                    popped = self.skip_stack.pop()
                    if popped == tag:
                        break
            return
        if tag == "title":
            self.title = _clean_text("".join(self.title_parts))
            self.title_parts = []
            self.title_open = False
            return
        if re.fullmatch(r"h[1-6]", tag) and self.heading_capture is not None:
            self._finish_heading()
            return
        if tag in {"td", "th"} and self.current_table is not None:
            cell = self.current_table.pop("_cell", None)
            row = self.current_table["rows"][-1] if self.current_table["rows"] else None
            if cell is not None and row is not None:
                value = _clean_text("".join(cell.pop("text_parts")))
                row["cells"].append({"value": value, **cell})
        elif tag == "caption" and self.current_table is not None:
            self.current_table["caption"] = _clean_text("".join(self.current_table.pop("_caption_parts", [])))
        elif tag == "tr" and self.current_table is not None and self.current_table["rows"]:
            row = self.current_table["rows"][-1]
            row_text = " | ".join(cell["value"] for cell in row["cells"] if cell["value"])
            if row_text:
                self.page_blocks.append(row_text)
                if self.section_index is None:
                    self.sections.append({
                        "section_id": f"section-{len(self.sections) + 1}",
                        "heading": "Document content", "heading_level": 0,
                        "heading_path": [], "text_blocks": [],
                    })
                    self.section_index = len(self.sections) - 1
                self.sections[self.section_index]["text_blocks"].append(row_text)
        elif tag == "table" and self.table_stack:
            table = self.table_stack.pop()
            table["headers"] = _html_headers(table["rows"])
            table["source_label"] = _explicit_table_label(table.get("caption"), table["headers"])
        elif tag in self._BLOCK_TAGS or tag == "br":
            self._flush_block()

    def handle_data(self, data: str) -> None:
        if self.skip_stack or not data:
            return
        if self.heading_capture is not None:
            self.heading_capture["parts"].append(data)
        elif self.title_open:
            self.title_parts.append(data)
        elif self.current_table is not None:
            cell = self.current_table.get("_cell")
            if cell is not None:
                cell["text_parts"].append(data)
            elif "_caption_parts" in self.current_table:
                self.current_table["_caption_parts"].append(data)
        else:
            self._append_visible(data)

    def close(self) -> None:
        super().close()
        self._finish_heading()
        self._flush_block()
        if self.truncated:
            self._warn("html_text_limit", "HTML visible text was truncated at the configured character limit.")
        for tag, count in sorted(self.excluded_elements.items()):
            self.warnings.append({
                "code": "excluded_html_elements",
                "message": f"Excluded {count} script/style/navigation or hidden '{tag}' element(s).",
            })

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)


def _int_attr(value: str | None, default: int) -> int:
    try:
        parsed = int(value or default)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _html_headers(rows: list[dict[str, Any]]) -> list[str | None]:
    header_row = next((row for row in rows if any(cell.get("is_header") for cell in row["cells"])), None)
    if header_row is None:
        return []
    return [cell["value"] for cell in header_row["cells"]]


def _explicit_table_label(caption: str | None, headers: list[str | None]) -> str | None:
    wording = " ".join([caption or "", *(header or "" for header in headers)]).casefold()
    if re.search(r"\bsoftware|application|platform\b", wording):
        return "software_listing_claim"
    if re.search(r"\bequipment|instrument|device|asset\b", wording):
        return "equipment_listing_claim"
    return None


def extract_html_document(content: bytes, *, limits: ExtractionLimits | None = None) -> dict[str, Any]:
    limits = limits or ExtractionLimits()
    if len(content) > limits.max_source_bytes:
        raise ExtractionError("source_too_large", f"HTML source exceeds {limits.max_source_bytes} bytes.")
    if not content:
        raise ExtractionError("empty_html", "HTML source is empty.")
    encoding = "utf-8"
    try:
        text = content.decode(encoding, errors="replace")
    except Exception as exc:
        raise ExtractionError("html_decode_error", f"Could not decode HTML: {exc}") from exc
    parser = _HTMLObservationParser(limits)
    try:
        parser.feed(text)
        parser.close()
    except Exception as exc:
        parser._warn("malformed_html_recovered", f"HTML parser recovered with a warning: {exc}")
        try:
            parser.close()
        except Exception:
            pass
    for table in parser.tables:
        table.pop("_cell", None)
        table.pop("_caption_parts", None)
        for row in table["rows"]:
            for cell in row["cells"]:
                cell["header"] = table["headers"][cell["column_index"]] if cell.get("is_header") else None
    page_text = "\n".join(parser.page_blocks)
    return {
        "document_type": "html",
        "title": parser.title,
        "page_text": page_text,
        "sections": parser.sections,
        "tables": parser.tables,
        "warnings": parser.warnings,
        "errors": [],
    }


def extract_pdf_document(content: bytes, *, limits: ExtractionLimits | None = None) -> dict[str, Any]:
    limits = limits or ExtractionLimits()
    if len(content) > limits.max_source_bytes:
        raise ExtractionError("source_too_large", f"PDF source exceeds {limits.max_source_bytes} bytes.")
    if not content.startswith(b"%PDF-"):
        raise ExtractionError("invalid_pdf_signature", "Cached PDF bytes do not begin with %PDF-.")
    try:
        import pdfplumber
    except ImportError as exc:
        raise ExtractionError("pdf_dependency_missing", "Install the pinned pdfplumber dependency.") from exc

    pages: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        with pdfplumber.open(__import__("io").BytesIO(content)) as pdf:
            metadata = {
                str(key).lstrip("/"): _metadata_value(value)
                for key, value in (pdf.metadata or {}).items()
                if value is not None
            }
            total_pages = len(pdf.pages)
            pages_to_process = min(total_pages, limits.max_pdf_pages)
            if total_pages > limits.max_pdf_pages:
                warnings.append({
                    "code": "pdf_page_limit",
                    "message": f"PDF has {total_pages} pages; processed only the first {pages_to_process}.",
                })
            total_chars = 0
            for page_number, page in enumerate(pdf.pages[:pages_to_process], 1):
                page_warnings: list[dict[str, str]] = []
                try:
                    extracted_text = page.extract_text() or ""
                except Exception as exc:
                    extracted_text = ""
                    page_warnings.append({"code": "pdf_text_extraction_error", "message": str(exc)})
                if len(extracted_text) > limits.max_page_text_chars:
                    extracted_text = extracted_text[:limits.max_page_text_chars]
                    page_warnings.append({
                        "code": "pdf_page_text_limit",
                        "message": f"Page text truncated at {limits.max_page_text_chars} characters.",
                    })
                available = max(0, limits.max_total_text_chars - total_chars)
                if len(extracted_text) > available:
                    extracted_text = extracted_text[:available]
                    page_warnings.append({
                        "code": "pdf_total_text_limit",
                        "message": "PDF text truncated at the configured document character limit.",
                    })
                total_chars += len(extracted_text)
                image_count = len(page.images or [])
                if not extracted_text.strip():
                    code = "scanned_or_image_only_page" if image_count else "pdf_page_no_text"
                    message = (
                        "Page contains image content but no extractable text; OCR was not run."
                        if image_count else "Page has no extractable text."
                    )
                    page_warnings.append({"code": code, "message": message})
                elif image_count and len(extracted_text.strip()) < 40:
                    page_warnings.append({
                        "code": "possible_scanned_page",
                        "message": "Page has images and little extractable text; it may be scanned or only partly text-readable.",
                    })

                tables = []
                try:
                    extracted_tables = page.extract_tables() or []
                    if len(extracted_tables) > limits.max_tables_per_page:
                        extracted_tables = extracted_tables[:limits.max_tables_per_page]
                        page_warnings.append({"code": "pdf_table_limit", "message": "Per-page table limit reached."})
                    for table_index, raw_table in enumerate(extracted_tables, 1):
                        if not raw_table:
                            continue
                        header_values = [_clean_text(str(cell or "")) for cell in raw_table[0]]
                        headers_explicit = _explicit_pdf_table_headers(header_values)
                        source_rows = raw_table[1:] if headers_explicit else raw_table
                        row_start = 2 if headers_explicit else 1
                        max_data_rows = max(0, limits.max_table_rows_per_page - (1 if headers_explicit else 0))
                        rows = []
                        for row_number, raw_row in enumerate(source_rows[:max_data_rows], row_start):
                            rows.append({
                                "row_number": row_number,
                                "cells": [
                                    {"column_index": column, "value": _clean_text(str(cell or ""))}
                                    for column, cell in enumerate(raw_row)
                                ],
                            })
                        if len(raw_table) > limits.max_table_rows_per_page:
                            page_warnings.append({"code": "pdf_table_row_limit", "message": "PDF table rows truncated."})
                        tables.append({
                            "table_id": f"pdf-page-{page_number}-table-{table_index}",
                            "page_number": page_number,
                            "caption": None,
                            "headers": header_values if headers_explicit else [],
                            "header_status": "explicit_pdf_first_row" if headers_explicit else "not_inferred",
                            "rows": rows,
                            "source_label": _explicit_table_label(None, header_values + ([
                                cell["value"] for cell in rows[0]["cells"]
                            ] if rows else [])),
                            "extraction_method": "pdfplumber_default_table_finder",
                        })
                except Exception as exc:
                    page_warnings.append({"code": "pdf_table_extraction_error", "message": str(exc)})
                pages.append({
                    "page_number": page_number,
                    "text": extracted_text,
                    "text_status": "extractable" if extracted_text.strip() else (
                        "image_only_or_scanned" if image_count else "no_text_available"
                    ),
                    "image_count": image_count,
                    "tables": tables,
                    "warnings": page_warnings,
                })
                for warning in page_warnings:
                    warnings.append({"page_number": page_number, **warning})
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError("malformed_pdf", f"Could not safely parse PDF: {exc}") from exc
    return {
        "document_type": "pdf",
        "metadata": metadata,
        "total_pages": total_pages,
        "processed_pages": len(pages),
        "pages": pages,
        "warnings": warnings,
        "errors": [],
    }


def _metadata_value(value: Any) -> str:
    text = str(value).strip()
    return text[:2_000]


class BatchContentExtractor:
    """Extract cached source documents while preserving per-college boundaries."""

    def __init__(
        self,
        batch: Any,
        source_registry: SourceRegistry,
        *,
        limits: ExtractionLimits | None = None,
    ):
        self.batch = batch
        self.registry = source_registry
        if source_registry.batch_id != batch.manifest["batch_id"]:
            raise ExtractionError("batch_mismatch", "Source registry belongs to a different batch.")
        self.batch_directory = Path(batch.directory)
        self.limits = limits or ExtractionLimits()

    def process_batch(self, *, discovery_outcomes: dict[int, dict[str, str]] | None = None) -> dict[str, Any]:
        manifest = self.batch.manifest
        if len(manifest["colleges"]) != EXPECTED_BATCH_COLLEGES:
            raise ExtractionError("invalid_batch_size", "Extraction requires a 24-college batch.")
        if discovery_outcomes is None:
            discovery_outcomes = {}
        if not isinstance(discovery_outcomes, dict):
            raise ExtractionError("invalid_discovery_outcomes", "discovery_outcomes must map directory IDs to outcome objects.")
        known_ids = {college["directory_id"] for college in manifest["colleges"]}
        if any(isinstance(key, bool) or not isinstance(key, int) or key not in known_ids for key in discovery_outcomes):
            raise ExtractionError("invalid_discovery_outcomes", "discovery_outcomes contains an unknown directory ID.")
        for directory_id, outcome in discovery_outcomes.items():
            if not isinstance(outcome, dict) or outcome.get("status") not in {
                "not_started", "completed", "blocked", "failed",
            }:
                raise ExtractionError("invalid_discovery_outcomes", f"Invalid source discovery outcome for directory {directory_id}.")
            reason = outcome.get("reason")
            if outcome["status"] in {"completed", "blocked", "failed"} and (
                not isinstance(reason, str) or not reason.strip()
            ):
                raise ExtractionError(
                    "invalid_discovery_outcomes",
                    f"Source discovery outcome for directory {directory_id} requires a reason.",
                )
            if reason is not None and not isinstance(reason, str):
                raise ExtractionError("invalid_discovery_outcomes", "Discovery reasons must be strings.")
        colleges_report = []
        for college in manifest["colleges"]:
            outcome = discovery_outcomes.get(college["directory_id"], {"status": "not_started"})
            colleges_report.append(self._process_college(college, manifest["snapshot_hash"], outcome))
        summary = {
            "schema_version": "batch_extraction_summary_v1",
            "batch_id": manifest["batch_id"],
            "snapshot_hash": manifest["snapshot_hash"],
            "extractor_version": EXTRACTOR_VERSION,
            "generated_at": _utc_now(),
            "college_count": len(colleges_report),
            "summary": {
                "source_discovery_not_started": sum(item["source_discovery_status"] == "not_started" for item in colleges_report),
                "source_discovery_completed_with_sources": sum(item["source_discovery_status"] == "completed_with_sources" for item in colleges_report),
                "source_discovery_completed_with_zero_sources": sum(item["source_discovery_status"] == "completed_with_zero_sources" for item in colleges_report),
                "source_discovery_blocked": sum(item["source_discovery_status"] == "blocked" for item in colleges_report),
                "source_discovery_failed": sum(item["source_discovery_status"] == "failed" for item in colleges_report),
                "extraction_completed_successfully": sum(item["extraction_status"] == "completed_successfully" for item in colleges_report),
                "extraction_partially_completed": sum(item["extraction_status"] == "partially_completed" for item in colleges_report),
                "extraction_failed": sum(item["extraction_status"] == "failed" for item in colleges_report),
                "extraction_blocked": sum(item["extraction_status"] == "blocked" for item in colleges_report),
                "extraction_not_started": sum(item["extraction_status"] == "not_started" for item in colleges_report),
                "colleges_with_no_sources_registered": sum(item["extraction_status"] == "no_sources_registered" for item in colleges_report),
                "sources_succeeded": sum(item["sources_succeeded"] for item in colleges_report),
                "sources_failed": sum(item["sources_failed"] for item in colleges_report),
                "sources_reused": sum(item["sources_reused"] for item in colleges_report),
            },
            "colleges": colleges_report,
        }
        _write_versioned_summary(self.batch_directory, "batch_extraction_summary", _json_bytes(summary))
        return summary

    def _process_college(
        self,
        college: dict[str, Any],
        snapshot_hash: str,
        discovery_outcome: dict[str, str],
    ) -> dict[str, Any]:
        directory_id = college["directory_id"]
        base = {
            "college_directory_id": directory_id,
            "campus_id": college.get("campus_id"),
            "institution_name": college.get("institution_name"),
            "college_state": college.get("state"),
            "source_discovery_status": "not_started",
            "source_discovery_reason": discovery_outcome.get("reason"),
            "extraction_status": "not_started",
            "extraction_reason": None,
            "sources_seen": 0,
            "sources_active": 0,
            "sources_quarantined": 0,
            "sources_succeeded": 0,
            "sources_failed": 0,
            "sources_reused": 0,
            "artifacts": [],
            "errors": [],
        }
        if college.get("state") == "identity_blocked":
            base.update({
                "source_discovery_status": "blocked",
                "source_discovery_reason": "Campus mapping is ambiguous or unresolved.",
                "extraction_status": "blocked",
                "extraction_reason": "Campus mapping is ambiguous or unresolved.",
            })
            return base
        try:
            require_campus_identity_review(self.batch, directory_id, college.get("campus_id"))
        except InvalidTransition:
            base.update({
                "source_discovery_status": "blocked",
                "source_discovery_reason": "Human campus identity review is required before associating sources.",
                "extraction_status": "blocked",
                "extraction_reason": "Human campus identity review is required before extraction.",
            })
            return base

        if discovery_outcome["status"] == "not_started":
            base["extraction_reason"] = "Source discovery has not been explicitly completed."
            return base
        if discovery_outcome["status"] in {"blocked", "failed"}:
            status = discovery_outcome["status"]
            reason = discovery_outcome["reason"].strip()
            base.update({
                "source_discovery_status": status,
                "source_discovery_reason": reason,
                "extraction_status": "blocked",
                "extraction_reason": f"Extraction did not start because source discovery {status}.",
            })
            if status == "failed":
                base["errors"].append({"code": "source_discovery_failed", "message": reason})
            return base

        try:
            all_sources = self.registry.list_sources(directory_id)
            sources = self.registry.list_active_sources(directory_id)
            conflicts = self.registry.list_conflicts(directory_id)
        except Exception as exc:
            base.update({
                "source_discovery_status": "failed",
                "source_discovery_reason": "Could not read the registered source list.",
                "extraction_status": "blocked",
                "extraction_reason": "Extraction could not start because the source registry was unavailable.",
                "errors": [{"code": "source_registry_error", "message": str(exc)}],
            })
            return base
        base["sources_seen"] = len(all_sources)
        base["sources_active"] = len(sources)
        base["sources_quarantined"] = sum(row.get("source_status") != "active" for row in all_sources)
        base["source_discovery_status"] = "completed_with_sources" if all_sources else "completed_with_zero_sources"
        base["source_discovery_reason"] = discovery_outcome["reason"].strip()
        if not all_sources:
            base["extraction_status"] = "no_sources_registered"
            base["extraction_reason"] = "Discovery was explicitly completed; no sources were registered. This is not evidence that infrastructure is absent."
            return base
        if not sources:
            base["extraction_status"] = "blocked"
            base["extraction_reason"] = "Registered sources are quarantined or have no valid quarantine state; no source was extracted."
            base["errors"].extend({"code": "source_quarantined", "source_id": row.get("source_id")} for row in all_sources if row.get("source_status") != "active")
            return base
        base["extraction_status"] = "failed"
        successful_hashes: dict[str, str] = {"directory_snapshot": snapshot_hash}
        successful_hashes["active_source_set"] = hashlib.sha256(_json_bytes(sorted(row["source_id"] for row in sources))).hexdigest()
        successful_hashes["quarantine_set"] = hashlib.sha256(_json_bytes(sorted(
            conflict["conflict_id"] for conflict in conflicts
        ))).hexdigest()
        completed_units: list[str] = []
        for source in sources:
            source_id = source.get("source_id")
            try:
                result, reused = self.extract_source(directory_id, source_id)
                base["artifacts"].append(result["artifact_path"])
                if reused:
                    base["sources_reused"] += 1
                if result["status"] == "succeeded":
                    base["sources_succeeded"] += 1
                    content_hash = result["provenance"].get("content_sha256")
                    if content_hash:
                        successful_hashes[f"source:{source_id}"] = content_hash
                        completed_units.append(f"{source_id}:{content_hash}")
                else:
                    base["sources_failed"] += 1
                    base["errors"].extend(result.get("errors", []))
            except Exception as exc:
                base["sources_failed"] += 1
                base["errors"].append({
                    "source_id": source_id,
                    "code": "source_extraction_failure",
                    "message": str(exc),
                })

        if base["sources_failed"] and (base["sources_succeeded"] or base["sources_reused"]):
            base["extraction_status"] = "partially_completed"
        elif base["sources_failed"]:
            base["extraction_status"] = "failed"
        else:
            base["extraction_status"] = "completed_successfully"
        checkpoint_id = hashlib.sha256(_json_bytes({
            "directory_id": directory_id,
            "snapshot_hash": snapshot_hash,
            "extractor_version": EXTRACTOR_VERSION,
            "successful_hashes": successful_hashes,
        })).hexdigest()
        try:
            existing = self.batch.college(directory_id).get("checkpoint")
            if not existing or existing.get("checkpoint_id") != checkpoint_id:
                self.batch.record_checkpoint(
                    directory_id,
                    checkpoint_id=checkpoint_id,
                    stage="html_pdf_extraction",
                    completed_units=completed_units,
                    input_hashes=successful_hashes,
                    metadata={
                        "status": base["extraction_status"],
                        "sources_seen": base["sources_seen"],
                        "sources_succeeded": base["sources_succeeded"],
                        "sources_failed": base["sources_failed"],
                        "extractor_version": EXTRACTOR_VERSION,
                    },
                )
        except Exception as exc:
            base["errors"].append({"code": "checkpoint_error", "message": str(exc)})
            if base["extraction_status"] == "completed_successfully":
                base["extraction_status"] = "partially_completed"
        return base

    def extract_source(self, directory_id: int, source_id: str) -> tuple[dict[str, Any], bool]:
        if not isinstance(source_id, str) or not _SOURCE_ID.fullmatch(source_id):
            raise ExtractionError("invalid_source_id", "Source ID is malformed.")
        with self.registry.source_operation_lock(directory_id, source_id):
            return self._extract_source_locked(directory_id, source_id)

    def _extract_source_locked(self, directory_id: int, source_id: str) -> tuple[dict[str, Any], bool]:
        if not isinstance(source_id, str) or not _SOURCE_ID.fullmatch(source_id):
            raise ExtractionError("invalid_source_id", "Source ID is malformed.")
        try:
            source = self.registry.require_active_source(directory_id, source_id)
        except SourceRecordError as exc:
            raise ExtractionError("source_record_error", str(exc)) from exc
        if source["batch_id"] != self.registry.batch_id or source["college_directory_id"] != directory_id:
            raise ExtractionError("source_boundary_error", "Source is outside this batch/college boundary.")
        try:
            require_campus_identity_review(self.batch, directory_id, source.get("campus_id"))
        except InvalidTransition as exc:
            raise ExtractionError("identity_review_required", str(exc)) from exc

        cached_bytes: bytes | None = None
        cache_error: ExtractionError | None = None
        try:
            cached_bytes = self._read_cached_source(source)
        except ExtractionError as exc:
            cache_error = exc
        content_hash = source.get("content_sha256") if cached_bytes is not None else None
        base_artifact_path = self._artifact_path(directory_id, source_id, content_hash)
        existing_artifacts = self._existing_artifacts(base_artifact_path, source, content_hash)
        successful = next((item for _, item in reversed(existing_artifacts) if item.get("status") == "succeeded"), None)
        if successful is not None:
            return successful, True
        existing = existing_artifacts[-1][1] if existing_artifacts else None
        attempt_number = len(existing_artifacts) + 1
        artifact_path = base_artifact_path if attempt_number == 1 else self._attempt_artifact_path(
            base_artifact_path, attempt_number,
        )

        provenance = self._provenance(source, directory_id, content_hash)
        extracted_at = _utc_now()
        try:
            if cache_error is not None:
                raise cache_error
            if cached_bytes is None:
                raise ExtractionError("missing_cached_source", "No valid cached source bytes are available.")
            content_type = source.get("content_type")
            if content_type in {"text/html", "application/xhtml+xml"}:
                extraction = extract_html_document(cached_bytes, limits=self.limits)
            elif content_type == "application/pdf":
                extraction = extract_pdf_document(cached_bytes, limits=self.limits)
            else:
                raise ExtractionError("unsupported_source_type", f"Cannot extract content type {content_type!r}.")
            result = {
                "schema_version": EXTRACTION_SCHEMA,
                "extractor_version": EXTRACTOR_VERSION,
                "status": "succeeded",
                "provenance": provenance,
                "extracted_at": extracted_at,
                "interpretation_limitations": [
                    "This artifact contains extracted source text and layout only.",
                    "It does not verify infrastructure, approve a source, create candidates, or infer relationships.",
                ],
                "extraction": extraction,
                "errors": [],
                "attempt_history": existing.get("attempt_history", []) if existing else [],
            }
        except Exception as exc:
            error_code = exc.code if isinstance(exc, ExtractionError) else "extraction_error"
            result = {
                "schema_version": EXTRACTION_SCHEMA,
                "extractor_version": EXTRACTOR_VERSION,
                "status": "failed",
                "provenance": provenance,
                "extracted_at": extracted_at,
                "interpretation_limitations": [
                    "No infrastructure claim was verified or approved.",
                    "No parent relationships or candidate records were generated.",
                ],
                "extraction": None,
                "errors": [{"code": error_code, "message": str(exc)}],
                "attempt_history": existing.get("attempt_history", []) if existing else [],
            }
        result["attempt_history"].append({
            "attempted_at": extracted_at,
            "status": result["status"],
            "content_sha256": content_hash,
            "extractor_version": EXTRACTOR_VERSION,
            "error_codes": [item["code"] for item in result["errors"]],
        })
        result["artifact_path"] = artifact_path.relative_to(self.batch_directory).as_posix()
        self._write_artifact(artifact_path, result)
        return result, False

    def _read_cached_source(self, source: dict[str, Any]) -> bytes:
        digest = source.get("content_sha256")
        relative_text = source.get("cache_path")
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ExtractionError("missing_content_hash", "Source registry has no valid cached content hash.")
        if not isinstance(relative_text, str):
            raise ExtractionError("missing_cache_path", "Source registry has no cache path.")
        relative = Path(relative_text)
        if relative.is_absolute() or relative.drive or ".." in relative.parts:
            raise ExtractionError("unsafe_cache_path", "Cache path is not a safe relative path.")
        path = self.batch_directory / relative
        try:
            resolved_batch = self.batch_directory.resolve()
            resolved_path = path.resolve(strict=True)
            if not resolved_path.is_relative_to(resolved_batch):
                raise ExtractionError("cache_path_escape", "Resolved cache path leaves the batch directory.")
            size = resolved_path.stat().st_size
            if size > self.limits.max_source_bytes:
                raise ExtractionError("source_too_large", f"Cached source exceeds {self.limits.max_source_bytes} bytes.")
            with resolved_path.open("rb") as stream:
                content = stream.read(self.limits.max_source_bytes + 1)
        except ExtractionError:
            raise
        except OSError as exc:
            raise ExtractionError("missing_cached_source", f"Cannot read cached source: {exc}") from exc
        if len(content) > self.limits.max_source_bytes:
            raise ExtractionError("source_too_large", f"Cached source exceeds {self.limits.max_source_bytes} bytes.")
        actual_hash = hashlib.sha256(content).hexdigest()
        if actual_hash != digest:
            raise ExtractionError("content_hash_mismatch", f"Cached bytes hash {actual_hash} does not match registry {digest}.")
        return content

    def _provenance(self, source: dict[str, Any], directory_id: int, content_hash: str | None) -> dict[str, Any]:
        college = self.batch.college(directory_id)
        return {
            "batch_id": self.registry.batch_id,
            "college_directory_id": directory_id,
            "campus_id": college.get("campus_id"),
            "institution_name": college.get("institution_name"),
            "source_registry_record_id": source["source_id"],
            "source_url": source["source_url"],
            "final_url": source.get("last_final_url"),
            "cached_content_sha256": content_hash,
            "original_document_filename": _safe_original_filename(source["source_url"], source.get("content_type") or "text/html"),
            "content_type": source.get("content_type"),
        }

    def _artifact_path(self, directory_id: int, source_id: str, content_hash: str | None) -> Path:
        college = self.batch.college(directory_id)
        workspace = college["workspace"]
        marker = content_hash if content_hash else "nohash"
        # Keep the path short for Windows while retaining the full content hash.
        return self.batch_directory / Path(workspace) / "extractions" / f"{source_id}__{marker}__v1.json"

    @staticmethod
    def _attempt_artifact_path(base_path: Path, attempt_number: int) -> Path:
        return base_path.with_name(f"{base_path.stem}__r{attempt_number}{base_path.suffix}")

    def _existing_artifacts(
        self,
        base_path: Path,
        source: dict[str, Any],
        content_hash: str | None,
    ) -> list[tuple[Path, dict[str, Any]]]:
        if not base_path.parent.exists():
            return []
        pattern = f"{base_path.stem}*{base_path.suffix}"
        paths = [base_path] if base_path.exists() else []
        paths.extend(path for path in base_path.parent.glob(pattern) if path != base_path)
        paths.sort(key=lambda path: (0 if path == base_path else 1, path.name))
        return [(path, self._load_existing_artifact(path, source, content_hash)) for path in paths]

    def _load_existing_artifact(self, path: Path, source: dict[str, Any], content_hash: str | None) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as stream:
                value = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise ExtractionError("existing_artifact_corrupt", f"Existing extraction artifact is malformed: {exc}") from exc
        provenance = value.get("provenance") if isinstance(value, dict) else None
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != EXTRACTION_SCHEMA
            or value.get("extractor_version") != EXTRACTOR_VERSION
            or not isinstance(provenance, dict)
            or provenance.get("source_registry_record_id") != source.get("source_id")
            or provenance.get("cached_content_sha256") != content_hash
        ):
            raise ExtractionError("existing_artifact_mismatch", "Existing artifact does not match source/hash/version.")
        return value

    @staticmethod
    def _write_artifact(path: Path, result: dict[str, Any]) -> None:
        _atomic_create(path, _json_bytes(result))


def _atomic_create(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent.resolve()),
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            raise ExtractionError("artifact_exists", f"Extraction artifact already exists: {path}")
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass


def _write_versioned_summary(directory: Path, stem: str, content: bytes) -> Path:
    digest = hashlib.sha256(content).hexdigest()
    path = directory / f"{stem}_{digest}.json"
    try:
        _atomic_create(path, content)
    except ExtractionError as exc:
        if exc.code != "artifact_exists" or not path.is_file() or path.read_bytes() != content:
            raise
    return path
