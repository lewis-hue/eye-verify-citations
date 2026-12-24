"""Zero-dependency citation and DOI verification against Crossref and OpenAlex."""

from .parsers import (
    CitationClaim,
    extract_author_surnames,
    extract_dois_from_markdown,
    extract_dois_from_text,
    normalize_doi,
    parse_bibtex,
    scan_path,
)
from .verifier import (
    DoiVerificationResult,
    check_author_mismatch,
    check_year_mismatch,
    detect_crossref_retraction,
    verify_claims,
    verify_doi,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "CitationClaim",
    "DoiVerificationResult",
    "normalize_doi",
    "extract_author_surnames",
    "parse_bibtex",
    "extract_dois_from_markdown",
    "extract_dois_from_text",
    "scan_path",
    "detect_crossref_retraction",
    "check_author_mismatch",
    "check_year_mismatch",
    "verify_doi",
    "verify_claims",
]
