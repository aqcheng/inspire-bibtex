import unittest

from inspire_bib.parser import QueryKind, classify_query, parse_input_text


class TestClassifier(unittest.TestCase):
    def test_arxiv_variants(self):
        cases = [
            ("1207.7214", "1207.7214"),
            ("arXiv:1207.7214v2", "1207.7214"),
            ("https://arxiv.org/abs/2301.12345v3", "2301.12345"),
            ("https://arxiv.org/pdf/hep-th/9711200.pdf", "hep-th/9711200"),
            ("hep-th/9711200", "hep-th/9711200"),
            ("arXiv:math.AG/0601001v1", "math.AG/0601001"),
        ]
        for raw, expected in cases:
            q = classify_query(raw)
            self.assertEqual(q.kind, QueryKind.ARXIV, msg=raw)
            self.assertEqual(q.value, expected, msg=raw)

    def test_inspire_codes(self):
        for texkey in ("Maldacena:1997re", "CMS:2012qbp", "O'Raifeartaigh:1975nky", "texkey:Alwall:2014hca"):
            q = classify_query(texkey)
            self.assertEqual(q.kind, QueryKind.INSPIRE_TEXKEY, msg=texkey)

        for raw, expected in (
            ("451647", "451647"),
            ("inspire:451647", "451647"),
            ("https://inspirehep.net/literature/451647", "451647"),
        ):
            q = classify_query(raw)
            self.assertEqual(q.kind, QueryKind.INSPIRE_RECID, msg=raw)
            self.assertEqual(q.value, expected, msg=raw)

    def test_doi_and_bibcode_and_title(self):
        q_doi = classify_query("https://doi.org/10.1103/PhysRevLett.19.1264")
        self.assertEqual(q_doi.kind, QueryKind.DOI)
        self.assertEqual(q_doi.value, "10.1103/PhysRevLett.19.1264")

        q_bc = classify_query("2015ApJS..219...21Z")
        self.assertEqual(q_bc.kind, QueryKind.BIBCODE)
        self.assertEqual(q_bc.value, "2015ApJS..219...21Z")

        q_title = classify_query("The Large N limit of superconformal field theories and supergravity")
        self.assertEqual(q_title.kind, QueryKind.TITLE)


class TestParseInputText(unittest.TestCase):
    def test_comma_separated_mixed(self):
        text = "1207.7214, Maldacena:1997re, hep-th/9711200"
        queries = parse_input_text(text)
        self.assertEqual([q.kind for q in queries], [QueryKind.ARXIV, QueryKind.INSPIRE_TEXKEY, QueryKind.ARXIV])
        self.assertEqual([q.value for q in queries], ["1207.7214", "Maldacena:1997re", "hep-th/9711200"])

    def test_line_separated_preserves_title_with_comma(self):
        text = """
        # My citations
        1207.7214
        The automated computation of tree-level cross sections, and their matching to parton shower simulations
        Maldacena:1997re
        """
        queries = parse_input_text(text)
        self.assertEqual(len(queries), 3)
        self.assertEqual(queries[1].kind, QueryKind.TITLE)
        self.assertIn("and their matching", queries[1].value)

    def test_quoted_csv_title_with_comma(self):
        text = '"Quantum Gravity, Black Holes, and Holography", 1207.7214'
        queries = parse_input_text(text)
        self.assertEqual(len(queries), 2)
        self.assertEqual(queries[0].kind, QueryKind.TITLE)
        self.assertEqual(queries[0].value, "Quantum Gravity, Black Holes, and Holography")
        self.assertEqual(queries[1].kind, QueryKind.ARXIV)


if __name__ == "__main__":
    unittest.main()
