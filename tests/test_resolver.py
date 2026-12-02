import unittest
from unittest.mock import MagicMock

from inspire_bib.config import Config
from inspire_bib.inspire import InspireMatch
from inspire_bib.resolver import CitationResolver, MatchType, Source
from inspire_bib.scix import SciXMatch


class TestCitationResolver(unittest.TestCase):
    def test_exact_best_fit_scix_fallback_and_separators(self):
        cfg = Config(scix_api_key="dummy-key")
        inspire_mock = MagicMock()
        scix_mock = MagicMock()
        scix_mock.is_configured = True

        def fake_inspire_lookup(query):
            if query.value == "1207.7214":
                return InspireMatch(
                    control_number=1124337,
                    inspire_url="https://inspirehep.net/literature/1124337",
                    bibtex='@article{ATLAS:2012yve,\n    title = "{Higgs}",\n    url = "https://inspirehep.net/literature/1124337"\n}',
                    is_exact=True,
                    score=1.0,
                )
            if "Large N limit" in query.value:
                return InspireMatch(
                    control_number=451647,
                    inspire_url="https://inspirehep.net/literature/451647",
                    bibtex='@article{Maldacena:1997re,\n    title = "{AdS/CFT}",\n    url = "https://inspirehep.net/literature/451647"\n}',
                    is_exact=False,
                    score=0.82,
                )
            return None

        def fake_scix_lookup(query):
            if "Exoplanet" in query.value:
                return SciXMatch(
                    bibcode="2020ApJ...900...01X",
                    scix_url="https://scixplorer.org/abs/2020ApJ...900...01X",
                    bibtex='@ARTICLE{2020ApJ...900...01X,\n    title = "{Exoplanet Atmospheres}"\n}',
                    is_exact=True,
                    score=1.0,
                )
            return None

        inspire_mock.lookup.side_effect = fake_inspire_lookup
        scix_mock.lookup.side_effect = fake_scix_lookup

        resolver = CitationResolver(cfg, inspire_client=inspire_mock, scix_client=scix_mock)
        report = resolver.resolve_text(
            """
            1207.7214
            Large N limit superconformal
            Exoplanet Atmospheres
            Totally Nonexistent Paper XYZ123
            """
        )

        self.assertEqual(len(report.exact_matches), 2)
        self.assertEqual(report.exact_matches[0].source, Source.INSPIRE)
        self.assertEqual(report.exact_matches[1].source, Source.SCIX)
        self.assertEqual(len(report.best_fit_matches), 1)
        self.assertEqual(report.best_fit_matches[0].match_type, MatchType.BEST_FIT)
        self.assertEqual(len(report.unmatched), 1)

        bib = report.to_bibtex()
        exact_pos = bib.index("% Exact Matches")
        best_fit_pos = bib.index("% Best Fit Matches")
        unmatched_pos = bib.index("% Unmatched Queries")
        self.assertLess(exact_pos, best_fit_pos)
        self.assertLess(best_fit_pos, unmatched_pos)
        self.assertIn("https://inspirehep.net/literature/1124337", bib)
        self.assertIn("2020ApJ...900...01X", bib)
        self.assertIn("Maldacena:1997re", bib)

    def test_deduplication_prefers_exact_over_best_fit(self):
        cfg = Config(deduplicate=True)
        inspire_mock = MagicMock()
        scix_mock = MagicMock()
        scix_mock.is_configured = False

        def fake_lookup(query):
            is_exact = query.value == "Maldacena:1997re"
            return InspireMatch(
                control_number=451647,
                inspire_url="https://inspirehep.net/literature/451647",
                bibtex='@article{Maldacena:1997re,\n    url = "https://inspirehep.net/literature/451647"\n}',
                is_exact=is_exact,
                score=1.0 if is_exact else 0.80,
            )

        inspire_mock.lookup.side_effect = fake_lookup
        resolver = CitationResolver(cfg, inspire_client=inspire_mock, scix_client=scix_mock)
        report = resolver.resolve_text("Large N limit superconformal\nMaldacena:1997re")

        self.assertEqual(len(report.exact_matches), 1)
        self.assertEqual(len(report.best_fit_matches), 0)


class TestSciXClientMocked(unittest.TestCase):
    def test_scix_search_and_bibtex_export_strips_abstract(self):
        from inspire_bib.parser import classify_query
        from inspire_bib.scix import SciXClient

        session = MagicMock()
        session.headers = {}

        search_resp = MagicMock()
        search_resp.status_code = 200
        search_resp.json.return_value = {
            "response": {
                "docs": [
                    {
                        "bibcode": "2015ApJS..219...21Z",
                        "title": ["A Deep Near-infrared Survey"],
                        "doctype": "article",
                        "citation_count": 42,
                    }
                ]
            }
        }
        session.get.return_value = search_resp

        export_resp = MagicMock()
        export_resp.status_code = 200
        export_resp.json.return_value = {
            "export": (
                '@ARTICLE{2015ApJS..219...21Z,\n'
                '  author = {{Zhang}, M. and {Fang}, M.},\n'
                '  title = "{A Deep Near-infrared Survey}",\n'
                '  journal = {\\apjs},\n'
                '  abstract = "{Should be stripped}",\n'
                '  year = 2015\n'
                '}'
            )
        }
        session.post.return_value = export_resp

        cfg = Config(scix_api_key="test-token", max_authors=10)
        client = SciXClient(cfg, session=session)
        match = client.lookup(classify_query("A Deep Near-infrared Survey"))

        self.assertIsNotNone(match)
        assert match is not None
        self.assertTrue(match.is_exact)
        self.assertEqual(match.bibcode, "2015ApJS..219...21Z")
        self.assertNotIn("abstract", match.bibtex.lower())
        self.assertIn("2015ApJS..219...21Z", match.bibtex)

        # Verify Bearer token and maxauthor/authorcutoff payload were sent
        _, post_kwargs = session.post.call_args
        self.assertEqual(post_kwargs["headers"]["Authorization"], "Bearer test-token")
        self.assertEqual(post_kwargs["json"]["maxauthor"], 10)
        self.assertEqual(post_kwargs["json"]["authorcutoff"], 10)


if __name__ == "__main__":
    unittest.main()
