import unittest

from inspire_bib.bibtex import (
    parse_bibtex_entry,
    split_bibtex_authors,
    transform_inspire_bibtex,
    transform_scix_bibtex,
)


SAMPLE_PUBLISHED = r'''@article{Maldacena:1997re,
    author = "Maldacena, Juan Martin",
    title = "{The Large $N$ limit of superconformal field theories and supergravity}",
    eprint = "hep-th/9711200",
    archivePrefix = "arXiv",
    doi = "10.4310/ATMP.1998.v2.n2.a1",
    journal = "Adv. Theor. Math. Phys.",
    volume = "2",
    pages = "231--252",
    year = "1998"
}'''

SAMPLE_ARXIV_ONLY = r'''@article{Ying:2026wai,
    author = "Ying, Mingsheng",
    title = "{Quantum Program Verification Needs a New SAT/SMT Solver}",
    eprint = "2612.00595",
    archivePrefix = "arXiv",
    primaryClass = "cs.PL",
    month = "12",
    year = "2026"
}'''

SAMPLE_ELEVEN_AUTHORS_INSPIRE = r'''@article{Cerezo:2020jpv,
    author = "Cerezo, M. and others",
    title = "{Variational quantum algorithms}",
    eprint = "2012.09265",
    archivePrefix = "arXiv",
    primaryClass = "quant-ph",
    doi = "10.1038/s42254-021-00348-9",
    journal = "Nature Rev. Phys.",
    volume = "3",
    pages = "625--644",
    year = "2021"
}'''

SAMPLE_SCIX_WITH_ABSTRACT = r'''@ARTICLE{2024arXiv240100001A,
       author = {{A1}, F. and {A2}, F. and {A3}, F. and {A4}, F. and {A5}, F. and {A6}, F. and {A7}, F. and {A8}, F. and {A9}, F. and {A10}, F. and {A11}, F. and {A12}, F.},
        title = "{An ArXiv Preprint on SciX}",
      journal = {arXiv e-prints},
     keywords = {Astrophysics},
         year = 2024,
        month = jan,
     abstract = "{This is a long abstract with {nested braces} and
                   multiple lines that should be excluded.}",
archivePrefix = {arXiv},
       eprint = {2401.00001},
 primaryClass = {astro-ph.GA},
       adsurl = {https://ui.adsabs.harvard.edu/abs/2024arXiv240100001A}
}'''


class TestBibTeXTransform(unittest.TestCase):
    def test_inspire_url_added_and_published_stays_article(self):
        out = transform_inspire_bibtex(
            SAMPLE_PUBLISHED,
            inspire_url="https://inspirehep.net/literature/451647",
            inspire_metadata={
                "authors": [{"full_name": "Maldacena, Juan Martin"}],
                "publication_info": [{"journal_title": "Adv.Theor.Math.Phys."}],
                "arxiv_eprints": [{"value": "hep-th/9711200"}],
            },
        )
        entry = parse_bibtex_entry(out)
        self.assertEqual(entry.entry_type, "article")
        self.assertEqual(entry.cite_key, "Maldacena:1997re")
        self.assertEqual(entry.get_field_text("url"), "https://inspirehep.net/literature/451647")
        self.assertEqual(entry.get_field_text("journal"), "Adv. Theor. Math. Phys.")

    def test_arxiv_only_becomes_misc(self):
        out = transform_inspire_bibtex(
            SAMPLE_ARXIV_ONLY,
            inspire_url="https://inspirehep.net/literature/3235842",
            inspire_metadata={
                "authors": [{"full_name": "Ying, Mingsheng"}],
                "arxiv_eprints": [{"value": "2612.00595"}],
                "document_type": ["article"],
            },
        )
        entry = parse_bibtex_entry(out)
        self.assertEqual(entry.entry_type, "misc")
        self.assertEqual(entry.get_field_text("url"), "https://inspirehep.net/literature/3235842")

    def test_eleven_authors_restored_to_ten_plus_others(self):
        authors_meta = [{"full_name": f"Author{i}, First"} for i in range(1, 12)]
        out = transform_inspire_bibtex(
            SAMPLE_ELEVEN_AUTHORS_INSPIRE,
            inspire_url="https://inspirehep.net/literature/1837984",
            inspire_metadata={
                "authors": authors_meta,
                "publication_info": [{"journal_title": "Nature Rev.Phys."}],
            },
            max_authors=10,
        )
        entry = parse_bibtex_entry(out)
        parsed_authors = split_bibtex_authors(entry.get_field_text("author") or "")
        self.assertEqual(len(parsed_authors), 11)  # 10 named + "others"
        self.assertEqual(parsed_authors[0], "Author1, First")
        self.assertEqual(parsed_authors[9], "Author10, First")
        self.assertEqual(parsed_authors[10], "others")

    def test_ten_authors_preserved_without_others(self):
        ten_authors = " and ".join(f"Author{i}, F." for i in range(1, 11))
        raw = f'''@article{{Test:2020abc,
    author = "{ten_authors}",
    title = "{{Ten Authors}}",
    journal = "JHEP",
    year = "2020"
}}'''
        out = transform_inspire_bibtex(
            raw,
            inspire_url="https://inspirehep.net/literature/12345",
            inspire_metadata={
                "authors": [{"full_name": f"Author{i}, F."} for i in range(1, 11)],
                "publication_info": [{"journal_title": "JHEP"}],
            },
            max_authors=10,
        )
        entry = parse_bibtex_entry(out)
        parsed_authors = split_bibtex_authors(entry.get_field_text("author") or "")
        self.assertEqual(len(parsed_authors), 10)
        self.assertNotEqual(parsed_authors[-1], "others")

    def test_scix_strips_abstract_truncates_authors_and_converts_arxiv_to_misc(self):
        out = transform_scix_bibtex(SAMPLE_SCIX_WITH_ABSTRACT, max_authors=10)
        entry = parse_bibtex_entry(out)
        self.assertEqual(entry.entry_type, "misc")
        self.assertFalse(entry.has_field("abstract"))
        parsed_authors = split_bibtex_authors(entry.get_field_text("author") or "")
        self.assertEqual(len(parsed_authors), 11)
        self.assertEqual(parsed_authors[-1], "others")
        self.assertEqual(parsed_authors[9], "{A10}, F.")

    def test_nested_braces_and_accent_quotes(self):
        raw = r'''@article{Freye:2024tgn,
    author = {Freye, Arthur and M{\"u}ller, Jannis},
    title = {{Creating a Synthesizer from Schr{\"o}dinger's Equation}},
    eprint = "2402.01773",
    archivePrefix = "arXiv",
    year = "2024"
}'''
        out = transform_inspire_bibtex(
            raw,
            inspire_url="https://inspirehep.net/literature/999999",
            inspire_metadata={"arxiv_eprints": [{"value": "2402.01773"}]},
        )
        entry = parse_bibtex_entry(out)
        self.assertEqual(entry.entry_type, "misc")
        self.assertEqual(entry.get_raw_field("author"), r'{Freye, Arthur and M{\"u}ller, Jannis}')
        self.assertEqual(entry.get_field_text("url"), "https://inspirehep.net/literature/999999")


if __name__ == "__main__":
    unittest.main()
