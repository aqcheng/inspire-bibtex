import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from inspire_bib.config import load_config, write_starter_config


class TestConfig(unittest.TestCase):
    def test_toml_config_and_cli_override_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg_path.write_text(
                """
[api_keys]
scix_api_key = "from-file-scix"
inspire_api_key = "from-file-inspire"

[formatting]
max_authors = 8
arxiv_only_as_misc = true
""",
                encoding="utf-8",
            )

            with mock.patch.dict(os.environ, {}, clear=True):
                cfg = load_config(config_path=cfg_path)
                self.assertEqual(cfg.scix_api_key, "from-file-scix")
                self.assertEqual(cfg.inspire_api_key, "from-file-inspire")
                self.assertEqual(cfg.max_authors, 8)

            # Env overrides file
            with mock.patch.dict(os.environ, {"SCIX_API_KEY": "from-env-scix"}, clear=True):
                cfg = load_config(config_path=cfg_path)
                self.assertEqual(cfg.scix_api_key, "from-env-scix")

                # Explicit CLI override beats env and file
                cfg2 = load_config(config_path=cfg_path, scix_api_key="from-cli-scix", max_authors=12)
                self.assertEqual(cfg2.scix_api_key, "from-cli-scix")
                self.assertEqual(cfg2.max_authors, 12)

    def test_write_starter_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "sub" / "config.toml"
            created = write_starter_config(dest)
            self.assertTrue(created.is_file())
            cfg = load_config(config_path=created, use_env=False)
            self.assertEqual(cfg.max_authors, 10)
            self.assertIsNone(cfg.scix_api_key)


if __name__ == "__main__":
    unittest.main()
