import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from inspire_bib.bibtex import parse_bibtex_entries
from inspire_bib.config import Config, load_config
from inspire_bib.merge import merge_report_into_bibtex, parse_existing_bib_file
from inspire_bib.parser import classify_query
from inspire_bib.resolver import CitationResult, MatchType, ResolutionReport, Source


class TestBibTeXMerge(unittest.TestCase):
    def test_merge_appends_refreshes_and_promotes(self):
        initial_bib = """% ============================================================================
% Exact Matches
% ============================================================================

@misc{Ying:2026wai,
    author = "Ying, Mingsheng",
    title = "{Preprint v1}",
    eprint = "2612.00595",
    archivePrefix = "arXiv",
    year = "2026",
    url = "https://inspirehep.net/literature/3235842"
}

% ============================================================================
% Best Fit Matches
% ============================================================================

% Best fit for "Large N limit" (INSPIRE-HEP, similarity: 0.80)
@article{Maldacena:1997re,
    author = "Maldacena, Juan Martin",
    title = "{The Large $N$ limit of superconformal field theories and supergravity}",
    eprint = "hep-th/9711200",
    year = "1998",
    url = "https://inspirehep.net/literature/451647"
}

% ============================================================================
% Unmatched Queries
% ============================================================================
% - Retried Paper: Not found on INSPIRE-HEP
% - Still Missing: Not found on INSPIRE-HEP
"""

        # Second run:
        # 1. Ying:2026wai refreshed (now published as @article)
        # 2. Maldacena:1997re matched exactly -> promoted from Best Fit to Exact
        # 3. Brand new exact match (Retried Paper) -> added to Exact and cleared from Unmatched
        # 4. Brand new best-fit match -> added to Best Fit
        report = ResolutionReport(
            exact_matches=[
                CitationResult(
                    query=classify_query("2612.00595"),
                    match_type=MatchType.EXACT,
                    source=Source.INSPIRE,
                    bibtex=(
                        '@article{Ying:2026wai,\n'
                        '    author = "Ying, Mingsheng",\n'
                        '    title = "{Published Version}",\n'
                        '    eprint = "2612.00595",\n'
                        '    journal = "Phys. Rev. Lett.",\n'
                        '    year = "2026",\n'
                        '    url = "https://inspirehep.net/literature/3235842"\n'
                        '}'
                    ),
                    canonical_id="3235842",
                ),
                CitationResult(
                    query=classify_query("Maldacena:1997re"),
                    match_type=MatchType.EXACT,
                    source=Source.INSPIRE,
                    bibtex=(
                        '@article{Maldacena:1997re,\n'
                        '    author = "Maldacena, Juan Martin",\n'
                        '    title = "{The Large $N$ limit of superconformal field theories and supergravity}",\n'
                        '    eprint = "hep-th/9711200",\n'
                        '    year = "1998",\n'
                        '    url = "https://inspirehep.net/literature/451647"\n'
                        '}'
                    ),
                    canonical_id="451647",
                ),
                CitationResult(
                    query=classify_query("Retried Paper"),
                    match_type=MatchType.EXACT,
                    source=Source.SCIX,
                    bibtex='@ARTICLE{2020ApJ...900...01X,\n    title = "{Retried Paper}"\n}',
                    canonical_id="2020ApJ...900...01X",
                ),
            ],
            best_fit_matches=[
                CitationResult(
                    query=classify_query("Some Fuzzy Query"),
                    match_type=MatchType.BEST_FIT,
                    source=Source.INSPIRE,
                    bibtex='@article{Fuzzy:2024abc,\n    title = "{Some Fuzzy Paper}",\n    url = "https://inspirehep.net/literature/555"\n}',
                    canonical_id="555",
                    score=0.77,
                )
            ],
        )

        merged, stats = merge_report_into_bibtex(initial_bib, report)

        self.assertEqual(stats.updated_exact, 1)
        self.assertEqual(stats.promoted_to_exact, 1)
        self.assertEqual(stats.added_exact, 1)
        self.assertEqual(stats.added_best_fit, 1)

        parsed = parse_existing_bib_file(merged)
        self.assertEqual(
            [e.entry.cite_key for e in parsed.exact_entries],
            ["Ying:2026wai", "Maldacena:1997re", "2020ApJ...900...01X"],
        )
        # Ying:2026wai was refreshed in place to @article
        self.assertEqual(parsed.exact_entries[0].entry.entry_type, "article")
        self.assertEqual(parsed.exact_entries[0].entry.get_field_text("journal"), "Phys. Rev. Lett.")

        # Maldacena was removed from best_fit; only Fuzzy:2024abc remains
        self.assertEqual([e.entry.cite_key for e in parsed.best_fit_entries], ["Fuzzy:2024abc"])

        # Retried Paper removed from Unmatched; Still Missing preserved
        self.assertEqual([q for q, _ in parsed.unmatched_items], ["Still Missing"])

    def test_merge_preserves_handwritten_bib_and_preamble(self):
        handwritten = """@string{jhep = "JHEP"}

% Custom hand-written reference
@article{Custom:2010ab,
    author = "Doe, Jane",
    title = "{My Hand-Written Entry}",
    journal = jhep,
    year = "2010"
}
"""
        report = ResolutionReport(
            exact_matches=[
                CitationResult(
                    query=classify_query("Maldacena:1997re"),
                    match_type=MatchType.EXACT,
                    source=Source.INSPIRE,
                    bibtex='@article{Maldacena:1997re,\n    title = "{AdS/CFT}",\n    url = "https://inspirehep.net/literature/451647"\n}',
                    canonical_id="451647",
                )
            ]
        )

        merged, stats = merge_report_into_bibtex(handwritten, report)
        self.assertEqual(stats.added_exact, 1)
        self.assertIn('@string{jhep = "JHEP"}', merged)
        entries = parse_bibtex_entries(merged)
        self.assertEqual([e.cite_key for e in entries], ["Custom:2010ab", "Maldacena:1997re"])

    def test_best_fit_does_not_downgrade_existing_exact(self):
        existing = """% Exact Matches
@article{Maldacena:1997re,
    title = "{AdS/CFT}",
    url = "https://inspirehep.net/literature/451647"
}
"""
        report = ResolutionReport(
            best_fit_matches=[
                CitationResult(
                    query=classify_query("Large N limit"),
                    match_type=MatchType.BEST_FIT,
                    source=Source.INSPIRE,
                    bibtex='@article{Maldacena:1997re,\n    title = "{AdS/CFT}",\n    url = "https://inspirehep.net/literature/451647"\n}',
                    canonical_id="451647",
                    score=0.81,
                )
            ]
        )
        merged, stats = merge_report_into_bibtex(existing, report)
        self.assertEqual(stats.skipped_already_exact, 1)
        parsed = parse_existing_bib_file(merged)
        self.assertEqual(len(parsed.exact_entries), 1)
        self.assertEqual(len(parsed.best_fit_entries), 0)

    def test_default_output_file_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg_path.write_text('[output]\noutput_file = "refs/custom.bib"\n', encoding="utf-8")
            cfg = load_config(config_path=cfg_path, use_env=False)
            self.assertEqual(cfg.output_file, "refs/custom.bib")

            default_cfg = Config()
            self.assertEqual(default_cfg.output_file, "bib.bib")


if __name__ == "__main__":
    unittest.main()
