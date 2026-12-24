"""Unit tests for eye-verify-citations."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from eye_verify_citations import (
    CitationClaim,
    check_author_mismatch,
    check_year_mismatch,
    detect_crossref_retraction,
    extract_author_surnames,
    extract_dois_from_markdown,
    extract_dois_from_text,
    normalize_doi,
    parse_bibtex,
    scan_path,
    verify_claims,
    verify_doi,
)
from eye_verify_citations.cli import main as cli_main


def _mock_fetcher(responses: dict[str, tuple[dict | None, str | None]]):
    calls: list[str] = []

    def fetcher(url: str, user_agent: str, timeout: float):
        calls.append(url)
        for needle, payload in responses.items():
            if needle in url:
                return payload
        return None, None

    fetcher.calls = calls  # type: ignore[attr-defined]
    return fetcher


def test_normalize_doi_handles_urls_prefixes_and_balanced_parens():
    assert normalize_doi("https://doi.org/10.1038/nature12373.") == "10.1038/nature12373"
    assert normalize_doi("http://dx.doi.org/10.1126/science.1225829)") == "10.1126/science.1225829"
    assert normalize_doi("doi: 10.1016/S0140-6736(20)30183-5,") == "10.1016/S0140-6736(20)30183-5"
    assert normalize_doi("(10.1016/S0140-6736(20)30183-5))".lstrip("(")) == "10.1016/S0140-6736(20)30183-5"


def test_parse_bibtex_extracts_metadata_and_line_numbers():
    bib = """@article{lecun2015deep,
  title = {Deep learning},
  author = {LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal = {Nature},
  year = {2015},
  doi = {https://doi.org/10.1038/nature14539}
}

@inproceedings{muller2021,
  title = "Robust Citations",
  author = "M{\\"u}ller, Anna and Smith, John",
  year = 2021,
  url = {https://doi.org/10.1145/3292500.3330701}
}
"""
    claims = parse_bibtex(bib, source_file="refs.bib")
    assert len(claims) == 2
    assert claims[0].citation_key == "lecun2015deep"
    assert claims[0].doi == "10.1038/nature14539"
    assert claims[0].claimed_year == 2015
    assert claims[0].line_number == 1
    assert "LeCun" in claims[0].claimed_author

    assert claims[1].citation_key == "muller2021"
    assert claims[1].doi == "10.1145/3292500.3330701"
    assert claims[1].claimed_year == 2021
    assert claims[1].line_number == 9


def test_extract_dois_from_markdown_and_text():
    md = (
        "# Notes\n"
        "See [Nature paper](https://doi.org/10.1038/nature14539) and "
        "inline doi:10.1016/S0140-6736(20)30183-5.\n"
        "Bare reference: 10.1371/journal.pmed.0020124;\n"
    )
    claims = extract_dois_from_markdown(md, source_file="paper.md")
    assert [c.doi for c in claims] == [
        "10.1038/nature14539",
        "10.1016/S0140-6736(20)30183-5",
        "10.1371/journal.pmed.0020124",
    ]
    assert [c.line_number for c in claims] == [2, 2, 3]

    txt = "# comment\n10.1038/nature12373\nhttps://doi.org/10.1126/science.1225829\n"
    txt_claims = extract_dois_from_text(txt, source_file="dois.txt")
    assert [c.doi for c in txt_claims] == ["10.1038/nature12373", "10.1126/science.1225829"]


def test_author_and_year_mismatch_checks():
    assert extract_author_surnames("García-López, María and O'Connor, Liam") == [
        "garcia-lopez",
        "oconnor",
    ]
    mismatch, _ = check_author_mismatch("LeCun, Yann", ["Yann LeCun", "Yoshua Bengio"])
    assert mismatch is False

    mismatch, msg = check_author_mismatch("Vaswani, Ashish", ["Yann LeCun", "Yoshua Bengio"])
    assert mismatch is True
    assert "Vaswani" in msg

    ym, _ = check_year_mismatch(2015, [2015, 2016], tolerance=0)
    assert ym is False
    ym, msg = check_year_mismatch(2020, [2015], tolerance=0)
    assert ym is True
    assert "2020" in msg
    ym_tol, _ = check_year_mismatch(2016, [2015], tolerance=1)
    assert ym_tol is False


def test_detect_crossref_retraction_variants():
    assert detect_crossref_retraction({"update-to": [{"type": "retraction", "label": "Retraction"}]}) is True
    assert detect_crossref_retraction({"relation": {"is-retracted-by": [{"id": "10.1/x"}]}}) is True
    assert detect_crossref_retraction({"update-to": [{"type": "correction", "label": "Erratum"}]}) is False


def test_verify_doi_verified_mismatch_retracted_and_not_found():
    cr_valid = {
        "message": {
            "title": ["Deep learning"],
            "issued": {"date-parts": [[2015, 5, 28]]},
            "container-title": ["Nature"],
            "author": [{"given": "Yann", "family": "LeCun"}],
            "is-referenced-by-count": 50000,
        }
    }
    oa_valid = {
        "id": "https://openalex.org/W2919115771",
        "title": "Deep learning",
        "publication_year": 2015,
        "cited_by_count": 65000,
        "is_retracted": False,
        "open_access": {"is_oa": True, "oa_url": "https://example.org/paper.pdf"},
    }
    oa_retracted = {
        "id": "https://openalex.org/W999999",
        "title": "Retracted study",
        "publication_year": 2020,
        "is_retracted": True,
        "open_access": {"is_oa": False, "oa_url": ""},
    }

    fetcher = _mock_fetcher(
        {
            "api.crossref.org/works/10.1038%2Fnature14539": (cr_valid, None),
            "api.openalex.org/works/https://doi.org/10.1038%2Fnature14539": (oa_valid, None),
            "api.openalex.org/works/https://doi.org/10.1000%2Fretracted": (oa_retracted, None),
        }
    )

    res_ok = verify_doi(
        "10.1038/nature14539",
        claimed_author="LeCun, Yann",
        claimed_year=2015,
        fetcher=fetcher,
    )
    assert res_ok.status == "VERIFIED"
    assert res_ok.verified is True
    assert res_ok.author_mismatch is False
    assert res_ok.year_mismatch is False

    res_mis = verify_doi(
        "10.1038/nature14539",
        claimed_author="Smith, Jane",
        claimed_year=2019,
        fetcher=fetcher,
    )
    assert res_mis.status == "MISMATCH"
    assert res_mis.author_mismatch is True
    assert res_mis.year_mismatch is True

    res_ret = verify_doi("10.1000/retracted", fetcher=fetcher)
    assert res_ret.status == "RETRACTED"
    assert res_ret.is_retracted is True
    assert res_ret.retraction_source == "OpenAlex"

    res_404 = verify_doi("10.1038/does-not-exist-99999", fetcher=fetcher)
    assert res_404.status == "NOT_FOUND"
    assert res_404.verified is False


def test_verify_claims_caches_duplicate_dois():
    cr_valid = {
        "message": {
            "title": ["Deep learning"],
            "issued": {"date-parts": [[2015]]},
            "author": [{"given": "Yann", "family": "LeCun"}],
        }
    }
    fetcher = _mock_fetcher({"10.1038%2Fnature14539": (cr_valid, None)})
    claims = [
        CitationClaim(doi="10.1038/nature14539", claimed_author="LeCun", claimed_year=2015),
        CitationClaim(doi="10.1038/nature14539", claimed_author="WrongAuthor", claimed_year=2015),
    ]
    results = verify_claims(claims, delay=0.0, fetcher=fetcher)
    assert len(fetcher.calls) == 2  # 1 Crossref + 1 OpenAlex call total
    assert results[0].status == "VERIFIED"
    assert results[1].status == "MISMATCH"


def test_scan_path_and_cli_exports(tmp_path: Path, monkeypatch):
    bib_file = tmp_path / "refs.bib"
    bib_file.write_text(
        "@article{ok2015,\n"
        "  author = {LeCun, Yann},\n"
        "  year = {2015},\n"
        "  doi = {10.1038/nature14539}\n"
        "}\n",
        encoding="utf-8",
    )
    found = scan_path(tmp_path)
    assert len(found) == 1
    assert found[0].doi == "10.1038/nature14539"

    cr_valid = {
        "message": {
            "title": ["Deep learning"],
            "issued": {"date-parts": [[2015]]},
            "container-title": ["Nature"],
            "author": [{"given": "Yann", "family": "LeCun"}],
        }
    }
    fetcher = _mock_fetcher({"api.crossref.org/works/10.1038%2Fnature14539": (cr_valid, None)})
    monkeypatch.setattr("eye_verify_citations.verifier.fetch_json", fetcher)

    # Rebind default parameter in verify_claims for CLI call
    import eye_verify_citations.cli as cli_mod
    orig_verify = cli_mod.verify_claims

    def patched_verify(claims, **kwargs):
        kwargs["fetcher"] = fetcher
        return orig_verify(claims, **kwargs)

    monkeypatch.setattr(cli_mod, "verify_claims", patched_verify)

    out_json = tmp_path / "report.json"
    out_csv = tmp_path / "report.csv"
    rc = cli_main([str(bib_file), "--delay", "0", "--json", str(out_json), "--csv", str(out_csv)])
    assert rc == 0

    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(data) == 1
    assert data[0]["status"] == "VERIFIED"

    with out_csv.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["doi"] == "10.1038/nature14539"
