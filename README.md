# inspire-bib

A Python module and CLI tool that resolves comma- or line-separated **arXiv numbers**, **INSPIRE-HEP codes** (TeX keys or record IDs), **DOIs**, **ADS/SciX bibcodes**, and **paper titles** into a formatted BibTeX (`.bib`) file using the [INSPIRE-HEP REST API](https://github.com/inspirehep/rest-api-doc), with automatic fallback to [SciX / NASA ADS](https://scixplorer.org/help/api).

## Features

- **Official INSPIRE-HEP BibTeX**: Fetches BibTeX directly from INSPIRE's `?format=bibtex` endpoint so fields, keys, and formatting match the INSPIRE-HEP website.
- **INSPIRE URL Injection**: Sets `url = "https://inspirehep.net/literature/<recid>"` on every INSPIRE-HEP entry.
- **Unpublished / arXiv-only `@misc`**: Automatically changes entry type to `@misc` when a paper is only on arXiv and has no publisher/journal venue.
- **Author Truncation (`max_authors = 10`)**: Papers with more than 10 authors are truncated to the first 10 authors followed by `and others` (standard BibTeX syntax rendered as *et al.*). Because INSPIRE's built-in BibTeX truncates 11+ author papers down to 1 author, this tool uses INSPIRE's JSON metadata to restore all 10 leading authors.
- **Exact vs. Best-Fit Grouping**: Separates exact matches and fuzzy "best fit" matches with clear BibTeX `%` comment banners (plus an unmatched summary comment if any query fails).
- **Incremental `.bib` Updating**: Creates or updates `bib.bib` (configurable via `output_file` in `config.toml`) in place on subsequent runs — deduplicating by cite key / URL / arXiv eprint / DOI, refreshing updated entries, and promoting previously best-fit matches to exact matches.
- **SciX / NASA ADS Fallback**: Any entry not found on INSPIRE-HEP falls back to SciX (`/v1/search/query` + `/v1/export/bibtex`), excluding the `abstract` field.
- **Rate Limit Safe**: Respects INSPIRE-HEP's 15 requests / 5 seconds limit automatically with HTTP 429 backoff.
- **Cloud-Agent Friendly**: Installable directly from GitHub via `pip install git+...` and configurable via CLI flags, environment variables, or `config.toml`.

## Installation

### Local editable install
```bash
pip install -e .
```

### Direct install from GitHub (e.g., for cloud agents)
```bash
pip install git+https://github.com/<your-username>/<your-repo>.git
```

Or run directly from a cloned checkout without installing (only `requests` is required, Python 3.11+):
```bash
python -m inspire_bib --help
```

## Configuration (API Keys & Defaults)

Generate a starter `config.toml`:

```bash
inspire-bib --init-config
```

Or copy `config.example.toml` to `config.toml` and fill in your SciX/ADS token (obtainable from [scixplorer.org](https://scixplorer.org) under **Account → Settings → API Token**):

```toml
[api_keys]
scix_api_key = "your-scix-api-token"
inspire_api_key = "" # optional; INSPIRE read-only API is public

[output]
output_file = "bib.bib"

[formatting]
max_authors = 10
arxiv_only_as_misc = true
exclude_scix_abstract = true

[matching]
similarity_threshold = 0.65
```

**Precedence (highest to lowest):**
1. Command-line flags (`--scix-api-key`, `--inspire-api-key`, `-o/--output`, etc.)
2. Environment variables (`SCIX_API_KEY` / `ADS_API_KEY` / `ADS_DEV_KEY`, `INSPIRE_API_KEY`, `INSPIRE_BIB_OUTPUT`)
3. Config file (`--config <path>`, `./config.toml`, `./inspire_bib.toml`, or `~/.config/inspire_bib/config.toml`)
4. Built-in defaults

## CLI Usage

```bash
# First run: creates bib.bib (or the default file set in config.toml)
inspire-bib "1207.7214, Maldacena:1997re"

# Second run: merges new entries into existing bib.bib without duplicating existing ones
inspire-bib "2012.09265, 2612.00595"

# Target a specific .bib file (creates or updates in place)
inspire-bib citations.txt -o refs.bib

# Overwrite instead of merging into an existing file
inspire-bib citations.txt -o refs.bib --overwrite

# Print to stdout instead of writing a file
inspire-bib "Maldacena:1997re" --stdout

# Override SciX API key on the command line (or export SCIX_API_KEY in cloud environments)
inspire-bib -i citations.txt --scix-api-key YOUR_TOKEN
```

## Python Module Usage

```python
from inspire_bib import generate_bibtex, resolve_citations, update_bibtex_file

# Create or incrementally update bib.bib (or a custom path)
path, report, stats = update_bibtex_file(
    "1207.7214, Maldacena:1997re",
    scix_api_key="your-token-if-needed",
)
print(f"Updated {path}: +{stats.added_exact} exact, +{stats.added_best_fit} best-fit")

# Or get a BibTeX string directly in memory
bib = generate_bibtex(["2012.09265", "Large N limit superconformal field theories"])
print(bib)
```
