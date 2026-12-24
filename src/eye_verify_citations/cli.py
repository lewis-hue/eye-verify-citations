"""Command-line interface for eye-verify-citations."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from . import __version__
from .parsers import CitationClaim, normalize_doi, scan_path
from .verifier import DoiVerificationResult, verify_claims


def _collect_claims(
    inputs: list[str],
    file_path: Optional[Path],
    extensions: tuple[str, ...],
    claimed_author: str,
    claimed_year: Optional[int],
) -> list[CitationClaim]:
    claims: list[CitationClaim] = []

    if file_path is not None:
        if not file_path.exists():
            raise FileNotFoundError(f"Input file not found: {file_path}")
        claims.extend(scan_path(file_path, extensions=extensions))

    for item in inputs:
        candidate = Path(item)
        if candidate.exists():
            claims.extend(scan_path(candidate, extensions=extensions))
        else:
            doi = normalize_doi(item)
            if doi:
                claims.append(
                    CitationClaim(
                        doi=doi,
                        claimed_author=claimed_author,
                        claimed_year=claimed_year,
                    )
                )

    return claims


def _format_location(result: DoiVerificationResult) -> str:
    if not result.source_file:
        return ""
    if result.line_number is not None:
        return f" @ {result.source_file}:{result.line_number}"
    return f" @ {result.source_file}"


def print_summary(results: list[DoiVerificationResult]) -> None:
    """Print a human-readable verification summary to stdout."""
    for r in results:
        sources = []
        if r.crossref_found:
            sources.append("Crossref")
        if r.openalex_found:
            sources.append("OpenAlex")
        src_label = "+".join(sources) if sources else "none"
        year_str = str(r.year) if r.year is not None else "n.d."
        title_str = r.title if r.title else "(no title)"
        loc_str = _format_location(r)
        key_str = f" [{r.citation_key}]" if r.citation_key else ""

        print(f"[{r.status}] {r.doi}{key_str} ({src_label}) | {year_str} | {title_str}{loc_str}")
        if r.mismatch_details:
            print(f"    Mismatch: {r.mismatch_details}")
        if r.retraction_source:
            print(f"    Retraction flagged by: {r.retraction_source}")
        if r.error:
            print(f"    Warning: {r.error}")

    total = len(results)
    verified = sum(1 for r in results if r.status == "VERIFIED")
    mismatches = sum(1 for r in results if r.status == "MISMATCH")
    retracted = sum(1 for r in results if r.status == "RETRACTED")
    not_found = sum(1 for r in results if r.status == "NOT_FOUND")
    print(
        f"\nSummary: {total} checked | {verified} verified | "
        f"{mismatches} metadata mismatch | {retracted} retracted | {not_found} not found"
    )


def _flatten_for_csv(result: DoiVerificationResult) -> dict:
    row = asdict(result)
    row["official_years"] = ";".join(str(y) for y in result.official_years)
    row["authors"] = "; ".join(result.authors)
    return row


def write_csv(results: list[DoiVerificationResult], path: Path) -> None:
    if not results:
        return
    rows = [_flatten_for_csv(r) for r in results]
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_json(results: list[DoiVerificationResult], path: Path) -> None:
    payload = [asdict(r) for r in results]
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verify-citations",
        description=(
            "Verify DOIs from BibTeX (.bib), Markdown (.md), plain text files, "
            "or raw CLI arguments against Crossref and OpenAlex."
        ),
    )
    parser.add_argument(
        "inputs",
        nargs="*",
        help="Raw DOIs, doi.org URLs, or file/directory paths to scan.",
    )
    parser.add_argument(
        "-f",
        "--file",
        dest="file_path",
        type=Path,
        help="Path to a .bib, .md, or plain text DOI list file.",
    )
    parser.add_argument(
        "--extensions",
        default=".bib,.md",
        help="Comma-separated file extensions when scanning directories (default: .bib,.md).",
    )
    parser.add_argument(
        "--author",
        default="",
        help="Expected author surname or string for raw CLI DOI mismatch checks.",
    )
    parser.add_argument(
        "--year",
        type=int,
        default=None,
        help="Expected publication year for raw CLI DOI mismatch checks.",
    )
    parser.add_argument(
        "--year-tolerance",
        type=int,
        default=0,
        help="Allowed +/- year tolerance for print vs online publication dates (default: 0).",
    )
    parser.add_argument(
        "--csv",
        dest="csv_path",
        type=Path,
        help="Write verification results to a CSV file.",
    )
    parser.add_argument(
        "--json",
        dest="json_path",
        type=Path,
        help="Write verification results to a JSON file.",
    )
    parser.add_argument(
        "--mailto",
        default="",
        help="Contact email for Crossref and OpenAlex polite pools.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.15,
        help="Delay in seconds between unique DOI lookups (default: 0.15).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="HTTP request timeout in seconds (default: 15.0).",
    )
    parser.add_argument(
        "--allow-mismatch",
        action="store_true",
        help="Do not fail with exit code 1 when author or year mismatches are detected.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    extensions = tuple(ext.strip() for ext in args.extensions.split(",") if ext.strip())
    try:
        claims = _collect_claims(
            inputs=args.inputs,
            file_path=args.file_path,
            extensions=extensions,
            claimed_author=args.author,
            claimed_year=args.year,
        )
    except FileNotFoundError as exc:
        parser.error(str(exc))

    if not claims:
        parser.error("No DOIs found. Pass raw DOIs, file/directory paths, or --file <path>.")

    contact = f" (mailto:{args.mailto})" if args.mailto else ""
    user_agent = f"eye-verify-citations/{__version__}{contact}"

    results = verify_claims(
        claims,
        user_agent=user_agent,
        timeout=args.timeout,
        delay=args.delay,
        year_tolerance=args.year_tolerance,
    )

    print_summary(results)

    if args.csv_path:
        write_csv(results, args.csv_path)
    if args.json_path:
        write_json(results, args.json_path)

    failing = 0
    for r in results:
        if r.status in {"NOT_FOUND", "RETRACTED"}:
            failing += 1
        elif r.status == "MISMATCH" and not args.allow_mismatch:
            failing += 1

    return 1 if failing > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
