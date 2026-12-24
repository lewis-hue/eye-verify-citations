"""Parsers for extracting DOIs and citation claims from BibTeX, Markdown, and text."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
INLINE_DOI_RE = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?(10\.\d{4,9}/[^\s\"'<>`\]\}]+)",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")
BIB_ENTRY_HEADER_RE = re.compile(r"@([a-zA-Z]+)\s*\{\s*([^,\s]+)\s*,")
LATEX_CMD_RE = re.compile(r"\\[a-zA-Z]+\s*")


@dataclass
class CitationClaim:
    """A single DOI occurrence with optional bibliographic metadata for mismatch checks."""

    doi: str
    source_file: str = ""
    line_number: Optional[int] = None
    citation_key: str = ""
    claimed_author: str = ""
    claimed_year: Optional[int] = None
    claimed_title: str = ""


def _trim_unbalanced_closing_parens(value: str) -> str:
    """Keep balanced parentheses inside DOIs such as Lancet S0140-6736(20)30183-5."""
    while value.endswith(")") and value.count(")") > value.count("("):
        value = value[:-1]
    return value


def normalize_doi(raw: str) -> str:
    """Normalize a raw DOI string or doi.org URL into canonical prefix/suffix form."""
    cleaned = raw.strip()
    cleaned = DOI_PREFIX_RE.sub("", cleaned)
    cleaned = cleaned.strip().rstrip(".,;:")
    cleaned = _trim_unbalanced_closing_parens(cleaned)
    cleaned = cleaned.rstrip(".,;:")
    return cleaned.strip()


def fold_ascii(text: str) -> str:
    """Strip diacritics and normalize a string to lowercase ASCII tokens."""
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    return ascii_only.lower()


def _clean_latex(value: str) -> str:
    cleaned = value.replace("{", "").replace("}", "")
    cleaned = LATEX_CMD_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def extract_author_surnames(author_field: str) -> list[str]:
    """Extract normalized author surnames from BibTeX or plain-text author strings."""
    if not author_field or not author_field.strip():
        return []

    cleaned = _clean_latex(author_field)
    cleaned = re.sub(r"\bet\s+al\.?", "", cleaned, flags=re.IGNORECASE)
    parts = re.split(r"\s+and\s+|;", cleaned, flags=re.IGNORECASE)

    surnames: list[str] = []
    for part in parts:
        token = part.strip().strip(",")
        if not token or token.lower() in {"others", "anonymous"}:
            continue
        if "," in token:
            surname_raw = token.split(",", 1)[0].strip()
        else:
            words = [w for w in re.split(r"\s+", token) if w]
            surname_raw = words[-1] if words else ""

        folded = re.sub(r"[^a-z0-9\-]", "", fold_ascii(surname_raw))
        if folded and len(folded) >= 2 and folded not in surnames:
            surnames.append(folded)

    return surnames


def _parse_bibtex_fields(body: str) -> dict[str, str]:
    """Parse key = {value} or key = "value" or key = 2020 pairs from a BibTeX body."""
    fields: dict[str, str] = {}
    idx = 0
    length = len(body)

    while idx < length:
        while idx < length and body[idx] in " \t\r\n,":
            idx += 1
        if idx >= length:
            break

        key_start = idx
        while idx < length and (body[idx].isalnum() or body[idx] in "_-"):
            idx += 1
        key = body[key_start:idx].strip().lower()
        if not key:
            idx += 1
            continue

        while idx < length and body[idx] in " \t\r\n":
            idx += 1
        if idx >= length or body[idx] != "=":
            while idx < length and body[idx] != ",":
                idx += 1
            continue
        idx += 1

        while idx < length and body[idx] in " \t\r\n":
            idx += 1
        if idx >= length:
            break

        if body[idx] == "{":
            depth = 1
            idx += 1
            val_start = idx
            while idx < length and depth > 0:
                if body[idx] == "{":
                    depth += 1
                elif body[idx] == "}":
                    depth -= 1
                idx += 1
            raw_val = body[val_start : idx - 1]
        elif body[idx] == '"':
            idx += 1
            val_start = idx
            while idx < length:
                if body[idx] == '"' and (idx == val_start or body[idx - 1] != "\\"):
                    break
                idx += 1
            raw_val = body[val_start:idx]
            if idx < length and body[idx] == '"':
                idx += 1
        else:
            val_start = idx
            while idx < length and body[idx] not in ",\r\n}":
                idx += 1
            raw_val = body[val_start:idx]

        fields[key] = re.sub(r"\s+", " ", raw_val.strip())

    return fields


def parse_bibtex(text: str, source_file: str = "") -> list[CitationClaim]:
    """Extract CitationClaim entries from a BibTeX string."""
    claims: list[CitationClaim] = []
    pos = 0
    length = len(text)

    while pos < length:
        match = BIB_ENTRY_HEADER_RE.search(text, pos)
        if not match:
            break

        entry_type = match.group(1).lower()
        citation_key = match.group(2).strip()
        start_line = text.count("\n", 0, match.start()) + 1

        open_brace = text.find("{", match.start())
        depth = 1
        cursor = open_brace + 1
        while cursor < length and depth > 0:
            ch = text[cursor]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            cursor += 1

        entry_body = text[match.end() : cursor - 1]
        pos = cursor

        if entry_type in {"comment", "preamble", "string"}:
            continue

        fields = _parse_bibtex_fields(entry_body)
        raw_doi = fields.get("doi", "")
        if not raw_doi and "url" in fields:
            url_match = INLINE_DOI_RE.search(fields["url"])
            if url_match:
                raw_doi = url_match.group(1)

        doi = normalize_doi(raw_doi)
        if not doi:
            continue

        claimed_year: Optional[int] = None
        for year_key in ("year", "date"):
            if year_key in fields:
                ym = YEAR_RE.search(fields[year_key])
                if ym:
                    claimed_year = int(ym.group(1))
                    break

        claimed_author = _clean_latex(fields.get("author", ""))
        claimed_title = _clean_latex(fields.get("title", ""))

        claims.append(
            CitationClaim(
                doi=doi,
                source_file=source_file,
                line_number=start_line,
                citation_key=citation_key,
                claimed_author=claimed_author,
                claimed_year=claimed_year,
                claimed_title=claimed_title,
            )
        )

    return claims


def extract_dois_from_markdown(text: str, source_file: str = "") -> list[CitationClaim]:
    """Extract DOIs from Markdown text with exact file and line numbers."""
    claims: list[CitationClaim] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        seen_on_line: set[str] = set()
        for match in INLINE_DOI_RE.finditer(line):
            doi = normalize_doi(match.group(1))
            if doi and doi.lower() not in seen_on_line:
                seen_on_line.add(doi.lower())
                claims.append(
                    CitationClaim(
                        doi=doi,
                        source_file=source_file,
                        line_number=line_no,
                    )
                )
    return claims


def extract_dois_from_text(text: str, source_file: str = "") -> list[CitationClaim]:
    """Extract DOIs from plain text files (one DOI per line or inline DOIs)."""
    claims: list[CitationClaim] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        matches = list(INLINE_DOI_RE.finditer(stripped))
        if matches:
            seen_on_line: set[str] = set()
            for match in matches:
                doi = normalize_doi(match.group(1))
                if doi and doi.lower() not in seen_on_line:
                    seen_on_line.add(doi.lower())
                    claims.append(
                        CitationClaim(
                            doi=doi,
                            source_file=source_file,
                            line_number=line_no,
                        )
                    )
        else:
            doi = normalize_doi(stripped)
            if doi.startswith("10.") and "/" in doi:
                claims.append(
                    CitationClaim(
                        doi=doi,
                        source_file=source_file,
                        line_number=line_no,
                    )
                )
    return claims


def scan_file(path: Path) -> list[CitationClaim]:
    """Scan a single .bib, .md, or plain text file for DOI claims."""
    text = path.read_text(encoding="utf-8", errors="replace")
    suffix = path.suffix.lower()
    if suffix == ".bib":
        return parse_bibtex(text, source_file=str(path))
    if suffix in {".md", ".markdown", ".qmd", ".rmd"}:
        return extract_dois_from_markdown(text, source_file=str(path))
    return extract_dois_from_text(text, source_file=str(path))


def scan_path(
    path: Path,
    extensions: tuple[str, ...] = (".bib", ".md"),
) -> list[CitationClaim]:
    """Scan a file or recursively scan a directory for citation claims."""
    if path.is_file():
        return scan_file(path)

    if not path.is_dir():
        return []

    normalized_exts = {ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in extensions}
    claims: list[CitationClaim] = []
    for candidate in sorted(path.rglob("*")):
        if not candidate.is_file():
            continue
        if any(part.startswith(".") and part not in {".", ".."} for part in candidate.parts):
            continue
        if candidate.suffix.lower() in normalized_exts:
            claims.extend(scan_file(candidate))
    return claims
