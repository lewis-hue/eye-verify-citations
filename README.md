# eye-verify-citations

A zero-dependency Python 3.9+ CLI and library for verifying DOIs in BibTeX (`.bib`), Markdown (`.md`), and plain-text reference files against **Crossref** and **OpenAlex**.

Built for literature reviews, theses, dissertations, and reproducible manuscripts where hallucinated DOIs, silent author/year drift, and retracted citations must be caught before submission.

Prefer a zero-install browser check? Use the free **[THE EYE Citation Verifier](https://app.anagumai.com/free-tools/citation-verifier)** or convert verified bibliographies with the **[BibTeX to APA Converter](https://app.anagumai.com/free-tools/bibtex-to-apa-converter)**. For full PDF-grounded literature reviews with clickable page-level citation receipts, see **[THE EYE by Anagum AI](https://app.anagumai.com)**.

## Features

- **Zero external runtime dependencies**: uses only the Python 3.9+ standard library (`urllib`, `json`, `csv`, `re`, `unicodedata`).
- **Multi-format scanning**: parses BibTeX `.bib` files (with entry keys, authors, years, and line numbers), Markdown `.md` files (`doi.org` links, `doi:` prefixes, and inline DOIs), plain text DOI lists, or raw CLI DOI arguments.
- **Dual scholarly verification**: resolves every DOI against both the **Crossref** REST API and the **OpenAlex** REST API with polite-pool `--mailto` support and per-run response caching.
- **Retraction detection**: checks both Crossref (`update-to`, `updated-by`, `relation.is-retracted-by`) and OpenAlex (`is_retracted`).
- **Author and year mismatch checks**: compares BibTeX (or `--author` / `--year` CLI) claims against authoritative Crossref and OpenAlex metadata, folding accents and LaTeX braces automatically.
- **Structured exports and CI exit codes**: exports JSON (`--json`) and CSV (`--csv`) audit logs and returns exit code `1` whenever any DOI is unresolved, retracted, or mismatched.

## Installation

Install from PyPI (once published) or directly from GitHub:

```bash
pip install eye-verify-citations
```

Or install straight from this repository:

```bash
pip install git+https://github.com/lewis-hue/eye-verify-citations.git
```

## Quick Start

Verify one or more raw DOIs:

```bash
verify-citations 10.1038/nature14539 10.1371/journal.pmed.0020124
```

Verify a raw DOI with explicit author and year mismatch checks:

```bash
verify-citations 10.1038/nature14539 --author "LeCun" --year 2015
```

Scan a BibTeX bibliography or an entire manuscript directory and export JSON + CSV reports:

```bash
verify-citations references.bib manuscript/ --mailto researcher@university.edu --json audit.json --csv audit.csv
```

Verify a plain text list of DOIs (one per line):

```bash
verify-citations --file dois.txt --csv verified.csv
```

### Exit Codes

| Exit Code | Meaning |
| --- | --- |
| `0` | All DOIs resolved in Crossref or OpenAlex with no retraction flags and no metadata mismatches. |
| `1` | One or more DOIs could not be resolved, were flagged as retracted, or had an author/year mismatch (pass `--allow-mismatch` to ignore mismatches in exit code). |

## Python API

```python
from pathlib import Path
from eye_verify_citations import scan_path, verify_claims, verify_doi

# Single DOI check with author/year verification
result = verify_doi(
    "10.1038/nature14539",
    claimed_author="LeCun, Yann",
    claimed_year=2015,
    user_agent="my-lab-audit/1.0 (mailto:researcher@university.edu)",
)
print(result.status, result.title, result.is_retracted)

# Batch scan a BibTeX file or manuscript folder
claims = scan_path(Path("references.bib"))
results = verify_claims(claims)
for item in results:
    print(item.status, item.citation_key, item.doi, item.mismatch_details)
```

## Free Web Tools & Companion Repositories

- **[Citation Verifier (Free Web Tool)](https://app.anagumai.com/free-tools/citation-verifier)**: paste DOIs or bibliographies directly in the browser for Crossref and OpenAlex checks.
- **[BibTeX to APA / MLA / IEEE Converter](https://app.anagumai.com/free-tools/bibtex-to-apa-converter)**: convert `.bib` and `.ris` files into formatted reference lists.
- **[THE EYE by Anagum AI](https://app.anagumai.com)**: citation-verified academic research workspace with private PDF vaults, evidence matrices, and page-level receipts.
- **[citation-integrity-benchmark-2026](https://github.com/lewis-hue/citation-integrity-benchmark-2026)**: open, reproducible benchmark dataset and evaluator for DOI resolution, author/year mismatch spoofing, and prose integrity signals.
- **[awesome-verifiable-research-ai](https://github.com/lewis-hue/awesome-verifiable-research-ai)**: curated catalog of verifiable scholarly databases, citation managers, and grounded research AI tools.

## Development & Tests

```bash
pip install -e ".[dev]"
pytest -q
```

## License

[MIT](./LICENSE)

[![Listed on NBOTS.com](https://nbots.com/badge.svg)](https://nbots.com/bot/the-eye)
