"""Command-line interface for inspire_bib."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

from .config import load_config, write_starter_config
from .merge import merge_report_into_bibtex
from .resolver import CitationResolver


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="inspire-bib",
        description=(
            "Fetch BibTeX citations from the INSPIRE-HEP REST API (with SciX/ADS fallback) "
            "given comma- or line-separated arXiv numbers, INSPIRE-HEP codes, or paper titles."
        ),
    )

    parser.add_argument(
        "inputs",
        nargs="*",
        help=(
            "Path to a text file containing citations, OR citation text/identifiers directly "
            "(comma- or line-separated). Omit to read from stdin or use -i/--input."
        ),
    )
    parser.add_argument(
        "-i",
        "--input",
        dest="input_file",
        metavar="FILE",
        help="Read citation queries from FILE (use '-' for stdin).",
    )
    parser.add_argument(
        "-o",
        "--output",
        dest="output_file",
        metavar="FILE",
        help=(
            "Write or update BibTeX in FILE (defaults to config `output_file`, normally "
            "'bib.bib'). Existing files are updated/merged in place unless --overwrite is set. "
            "Use '-' or --stdout to print to stdout instead."
        ),
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print BibTeX to stdout instead of creating/updating a .bib file.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite the output .bib file instead of merging into an existing file.",
    )
    parser.add_argument(
        "-c",
        "--config",
        dest="config_path",
        metavar="FILE",
        help=(
            "Path to a TOML or JSON config file. Defaults to ./config.toml, "
            "./inspire_bib.toml, or ~/.config/inspire_bib/config.toml if present."
        ),
    )
    parser.add_argument(
        "--init-config",
        nargs="?",
        const="config.toml",
        metavar="PATH",
        help="Create a starter config file (default: ./config.toml) and exit.",
    )

    api_group = parser.add_argument_group("API keys (override config file and environment variables)")
    api_group.add_argument(
        "--scix-api-key",
        "--ads-api-key",
        dest="scix_api_key",
        default=None,
        help="SciX / NASA ADS API Bearer token for fallback lookups.",
    )
    api_group.add_argument(
        "--inspire-api-key",
        dest="inspire_api_key",
        default=None,
        help="Optional INSPIRE-HEP API token (not required for public read-only requests).",
    )

    fmt_group = parser.add_argument_group("Parsing and formatting options")
    fmt_group.add_argument(
        "--delimiter",
        choices=("auto", "line", "comma"),
        default="auto",
        help="How to split input text (default: auto).",
    )
    fmt_group.add_argument(
        "--max-authors",
        type=int,
        default=None,
        help="Truncate author lists with more than N authors using `and others` (default: 10).",
    )
    fmt_group.add_argument(
        "--similarity-threshold",
        type=float,
        default=None,
        help="Minimum title similarity (0.0-1.0) for best-fit matches (default: 0.65).",
    )
    fmt_group.add_argument(
        "--no-arxiv-misc",
        action="store_true",
        help="Do not convert publisher-less arXiv-only entries to @misc.",
    )
    fmt_group.add_argument(
        "--keep-scix-abstract",
        action="store_true",
        help="Keep abstract fields in SciX fallback entries instead of excluding them.",
    )
    fmt_group.add_argument(
        "--keep-duplicates",
        action="store_true",
        help="Keep duplicate BibTeX entries if multiple inputs resolve to the same paper.",
    )
    fmt_group.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="HTTP request timeout in seconds (default: 20).",
    )

    log_group = parser.add_mutually_exclusive_group()
    log_group.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging.")
    log_group.add_argument("-q", "--quiet", action="store_true", help="Suppress warning messages.")

    return parser


def _read_input_text(args: argparse.Namespace) -> str:
    if args.input_file:
        if args.input_file == "-":
            return sys.stdin.read()
        return Path(args.input_file).read_text(encoding="utf-8")

    if args.inputs:
        # If a single positional argument points to an existing file, read from it
        if len(args.inputs) == 1:
            candidate = Path(args.inputs[0])
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        return "\n".join(args.inputs)

    if not sys.stdin.isatty():
        return sys.stdin.read()

    raise ValueError(
        "No input provided. Pass a file path, citation text arguments, -i/--input, or pipe via stdin."
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    log_level = logging.WARNING
    if args.verbose:
        log_level = logging.DEBUG
    elif args.quiet:
        log_level = logging.ERROR
    logging.basicConfig(level=log_level, format="%(levelname)s: %(message)s", stream=sys.stderr)

    if args.init_config:
        try:
            dest = write_starter_config(args.init_config)
        except FileExistsError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(f"Created starter config file at: {dest}", file=sys.stderr)
        return 0

    try:
        raw_text = _read_input_text(args)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    try:
        config = load_config(
            config_path=args.config_path,
            scix_api_key=args.scix_api_key,
            inspire_api_key=args.inspire_api_key,
            output_file=args.output_file if (args.output_file and args.output_file != "-") else None,
            max_authors=args.max_authors,
            arxiv_only_as_misc=False if args.no_arxiv_misc else None,
            exclude_scix_abstract=False if args.keep_scix_abstract else None,
            similarity_threshold=args.similarity_threshold,
            timeout=args.timeout,
            deduplicate=False if args.keep_duplicates else None,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error loading config: {exc}", file=sys.stderr)
        return 2

    resolver = CitationResolver(config)
    report = resolver.resolve_text(raw_text, delimiter=args.delimiter)

    write_to_stdout = args.stdout or args.output_file == "-"
    if write_to_stdout:
        sys.stdout.write(report.to_bibtex())
        return 0

    out_path = Path(config.output_file).expanduser()
    if out_path.is_file() and not args.overwrite:
        existing_text = out_path.read_text(encoding="utf-8")
        bibtex_output, stats = merge_report_into_bibtex(
            existing_text,
            report,
            deduplicate=config.deduplicate,
        )
        out_path.write_text(bibtex_output, encoding="utf-8")
        if not args.quiet:
            print(
                f"Updated {out_path}: "
                f"+{stats.added_exact} exact ({stats.updated_exact} refreshed, "
                f"{stats.promoted_to_exact} promoted), "
                f"+{stats.added_best_fit} best-fit ({stats.updated_best_fit} refreshed), "
                f"{stats.unmatched} unmatched",
                file=sys.stderr,
            )
    else:
        bibtex_output = report.to_bibtex()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(bibtex_output, encoding="utf-8")
        if not args.quiet:
            print(
                f"Wrote {len(report.exact_matches)} exact, "
                f"{len(report.best_fit_matches)} best-fit, "
                f"{len(report.unmatched)} unmatched -> {out_path}",
                file=sys.stderr,
            )

    return 0
