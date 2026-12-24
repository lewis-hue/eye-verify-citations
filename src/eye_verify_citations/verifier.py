"""Live Crossref and OpenAlex DOI verification, retraction checks, and metadata matching."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from .parsers import CitationClaim, extract_author_surnames, fold_ascii, normalize_doi

CROSSREF_BASE = "https://api.crossref.org/works/"
OPENALEX_BASE = "https://api.openalex.org/works/https://doi.org/"

JsonFetcher = Callable[[str, str, float], tuple[Optional[dict], Optional[str]]]


@dataclass
class DoiVerificationResult:
    """Verification outcome for a single DOI claim."""

    doi: str
    crossref_found: bool
    openalex_found: bool
    verified: bool
    status: str
    title: str
    year: Optional[int]
    official_years: list[int] = field(default_factory=list)
    venue: str = ""
    first_author: str = ""
    authors: list[str] = field(default_factory=list)
    cited_by_count: Optional[int] = None
    is_open_access: Optional[bool] = None
    is_retracted: Optional[bool] = None
    retraction_source: str = ""
    oa_url: str = ""
    source_file: str = ""
    line_number: Optional[int] = None
    citation_key: str = ""
    claimed_author: str = ""
    claimed_year: Optional[int] = None
    author_mismatch: bool = False
    year_mismatch: bool = False
    mismatch_details: str = ""
    error: str = ""


def fetch_json(
    url: str,
    user_agent: str,
    timeout: float = 15.0,
) -> tuple[Optional[dict], Optional[str]]:
    """Fetch JSON from an HTTP endpoint using the Python standard library."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None, f"HTTP {resp.status}"
            return json.loads(resp.read().decode("utf-8")), None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, None
        return None, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return None, str(exc)


def extract_crossref_years(msg: dict) -> list[int]:
    """Collect distinct official publication years reported by Crossref."""
    years: list[int] = []
    for key in ("published-print", "published-online", "issued", "created"):
        parts = (msg.get(key) or {}).get("date-parts")
        if parts and parts[0] and isinstance(parts[0][0], int):
            yr = parts[0][0]
            if yr not in years:
                years.append(yr)
    return years


def detect_crossref_retraction(msg: dict) -> bool:
    """Detect retraction signals in a Crossref work message."""
    for field_name in ("update-to", "updated-by"):
        updates = msg.get(field_name) or []
        if isinstance(updates, list):
            for entry in updates:
                if not isinstance(entry, dict):
                    continue
                combined = f"{entry.get('type', '')} {entry.get('label', '')}".lower()
                if "retract" in combined:
                    return True

    relation = msg.get("relation") or {}
    if isinstance(relation, dict):
        if relation.get("is-retracted-by"):
            return True

    return False


def _extract_authoritative_surnames(authors: list[str]) -> list[str]:
    surnames: list[str] = []
    for author in authors:
        for surname in extract_author_surnames(author):
            if surname not in surnames:
                surnames.append(surname)
    return surnames


def check_author_mismatch(
    claimed_author: str,
    authoritative_authors: list[str],
) -> tuple[bool, str]:
    """Compare claimed author surname(s) against authoritative authors."""
    if not claimed_author or not claimed_author.strip():
        return False, ""
    if not authoritative_authors:
        return False, ""

    claimed_surnames = extract_author_surnames(claimed_author)
    if not claimed_surnames:
        return False, ""

    auth_surnames = _extract_authoritative_surnames(authoritative_authors)
    if not auth_surnames:
        return False, ""

    auth_full_folded = [fold_ascii(a) for a in authoritative_authors]
    for cs in claimed_surnames:
        if cs in auth_surnames:
            return False, ""
        if any(cs in full for full in auth_full_folded):
            return False, ""

    shown_auth = ", ".join(authoritative_authors[:3])
    return True, f"claimed author '{claimed_author}' not in [{shown_auth}]"


def check_year_mismatch(
    claimed_year: Optional[int],
    official_years: list[int],
    tolerance: int = 0,
) -> tuple[bool, str]:
    """Compare claimed publication year against authoritative publication years."""
    if claimed_year is None or not official_years:
        return False, ""

    if any(abs(claimed_year - yr) <= tolerance for yr in official_years):
        return False, ""

    primary = official_years[0]
    return True, f"claimed year {claimed_year} != authoritative year {primary}"


def _lookup_doi_metadata(
    doi: str,
    user_agent: str,
    timeout: float,
    fetcher: JsonFetcher,
) -> dict:
    encoded = urllib.parse.quote(doi, safe="")
    cr_data, cr_err = fetcher(f"{CROSSREF_BASE}{encoded}", user_agent, timeout)
    oa_data, oa_err = fetcher(f"{OPENALEX_BASE}{encoded}", user_agent, timeout)

    cr_msg = (cr_data or {}).get("message") if isinstance(cr_data, dict) else None
    crossref_found = bool(cr_msg)
    openalex_found = bool(oa_data and isinstance(oa_data, dict) and oa_data.get("id"))

    title = ""
    official_years: list[int] = []
    venue = ""
    authors: list[str] = []
    cited_by_count: Optional[int] = None
    is_open_access: Optional[bool] = None
    is_retracted: Optional[bool] = None
    retraction_sources: list[str] = []
    oa_url = ""

    if cr_msg:
        titles = cr_msg.get("title") or []
        if titles:
            title = str(titles[0]).strip()
        official_years.extend(extract_crossref_years(cr_msg))
        containers = cr_msg.get("container-title") or []
        if containers:
            venue = str(containers[0]).strip()
        for a in cr_msg.get("author") or []:
            if not isinstance(a, dict):
                continue
            full_name = " ".join(
                part for part in (str(a.get("given", "")).strip(), str(a.get("family", "")).strip()) if part
            ).strip() or str(a.get("name", "")).strip()
            if full_name:
                authors.append(full_name)
        if isinstance(cr_msg.get("is-referenced-by-count"), int):
            cited_by_count = cr_msg["is-referenced-by-count"]
        if detect_crossref_retraction(cr_msg):
            is_retracted = True
            retraction_sources.append("Crossref")

    if openalex_found and oa_data:
        if not title and oa_data.get("title"):
            title = str(oa_data["title"]).strip()
        if isinstance(oa_data.get("publication_year"), int):
            oa_year = oa_data["publication_year"]
            if oa_year not in official_years:
                official_years.append(oa_year)
        primary_loc = oa_data.get("primary_location") or {}
        source = primary_loc.get("source") or {}
        if not venue and source.get("display_name"):
            venue = str(source["display_name"]).strip()
        if not authors:
            for authorship in oa_data.get("authorships") or []:
                name = str((authorship.get("author") or {}).get("display_name", "")).strip()
                if name:
                    authors.append(name)
        if isinstance(oa_data.get("cited_by_count"), int):
            cited_by_count = oa_data["cited_by_count"]
        oa_info = oa_data.get("open_access") or {}
        if isinstance(oa_info.get("is_oa"), bool):
            is_open_access = oa_info["is_oa"]
        oa_url = str(oa_info.get("oa_url") or "").strip()
        if isinstance(oa_data.get("is_retracted"), bool):
            if oa_data["is_retracted"]:
                is_retracted = True
                retraction_sources.append("OpenAlex")
            elif is_retracted is None:
                is_retracted = False

    errors: list[str] = []
    if cr_err:
        errors.append(f"Crossref: {cr_err}")
    if oa_err:
        errors.append(f"OpenAlex: {oa_err}")

    return {
        "crossref_found": crossref_found,
        "openalex_found": openalex_found,
        "verified": crossref_found or openalex_found,
        "title": title,
        "year": official_years[0] if official_years else None,
        "official_years": official_years,
        "venue": venue,
        "first_author": authors[0] if authors else "",
        "authors": authors,
        "cited_by_count": cited_by_count,
        "is_open_access": is_open_access,
        "is_retracted": is_retracted,
        "retraction_source": "+".join(retraction_sources),
        "oa_url": oa_url,
        "error": "; ".join(errors),
    }


def _evaluate_claim(
    claim: CitationClaim,
    meta: dict,
    year_tolerance: int = 0,
) -> DoiVerificationResult:
    author_mismatch = False
    year_mismatch = False
    details: list[str] = []

    if meta["verified"]:
        author_mismatch, author_msg = check_author_mismatch(claim.claimed_author, meta["authors"])
        if author_msg:
            details.append(author_msg)

        year_mismatch, year_msg = check_year_mismatch(
            claim.claimed_year,
            meta["official_years"],
            tolerance=year_tolerance,
        )
        if year_msg:
            details.append(year_msg)

    if not meta["verified"]:
        status = "NOT_FOUND"
    elif meta["is_retracted"]:
        status = "RETRACTED"
    elif author_mismatch or year_mismatch:
        status = "MISMATCH"
    else:
        status = "VERIFIED"

    return DoiVerificationResult(
        doi=claim.doi,
        crossref_found=meta["crossref_found"],
        openalex_found=meta["openalex_found"],
        verified=meta["verified"],
        status=status,
        title=meta["title"],
        year=meta["year"],
        official_years=list(meta["official_years"]),
        venue=meta["venue"],
        first_author=meta["first_author"],
        authors=list(meta["authors"]),
        cited_by_count=meta["cited_by_count"],
        is_open_access=meta["is_open_access"],
        is_retracted=meta["is_retracted"],
        retraction_source=meta["retraction_source"],
        oa_url=meta["oa_url"],
        source_file=claim.source_file,
        line_number=claim.line_number,
        citation_key=claim.citation_key,
        claimed_author=claim.claimed_author,
        claimed_year=claim.claimed_year,
        author_mismatch=author_mismatch,
        year_mismatch=year_mismatch,
        mismatch_details="; ".join(details),
        error=meta["error"],
    )


def verify_doi(
    doi: str,
    *,
    user_agent: str = "eye-verify-citations/0.1.0",
    timeout: float = 15.0,
    claimed_author: str = "",
    claimed_year: Optional[int] = None,
    year_tolerance: int = 0,
    fetcher: JsonFetcher = fetch_json,
) -> DoiVerificationResult:
    """Verify a single DOI against Crossref and OpenAlex."""
    normalized = normalize_doi(doi)
    claim = CitationClaim(
        doi=normalized,
        claimed_author=claimed_author,
        claimed_year=claimed_year,
    )
    meta = _lookup_doi_metadata(normalized, user_agent=user_agent, timeout=timeout, fetcher=fetcher)
    return _evaluate_claim(claim, meta, year_tolerance=year_tolerance)


def verify_claims(
    claims: Iterable[CitationClaim],
    *,
    user_agent: str = "eye-verify-citations/0.1.0",
    timeout: float = 15.0,
    delay: float = 0.15,
    year_tolerance: int = 0,
    fetcher: JsonFetcher = fetch_json,
) -> list[DoiVerificationResult]:
    """Verify a sequence of CitationClaim items with per-DOI response caching."""
    cache: dict[str, dict] = {}
    results: list[DoiVerificationResult] = []
    claim_list = list(claims)

    for idx, claim in enumerate(claim_list):
        key = claim.doi.lower()
        if key not in cache:
            if cache and delay > 0:
                time.sleep(delay)
            cache[key] = _lookup_doi_metadata(
                claim.doi,
                user_agent=user_agent,
                timeout=timeout,
                fetcher=fetcher,
            )
        results.append(_evaluate_claim(claim, cache[key], year_tolerance=year_tolerance))

    return results
