"""Configuration management for inspire_bib.

Precedence (highest to lowest):
1. Explicit CLI arguments / keyword overrides
2. Environment variables (SCIX_API_KEY / ADS_API_KEY / ADS_DEV_KEY, INSPIRE_API_KEY)
3. Config file (explicit --config, ./config.toml, ./inspire_bib.toml, or ~/.config/inspire_bib/config.toml)
4. Built-in defaults
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_INSPIRE_API_URL = "https://inspirehep.net/api"
DEFAULT_INSPIRE_WEB_URL = "https://inspirehep.net"
DEFAULT_SCIX_API_URL = "https://api.adsabs.harvard.edu/v1"
DEFAULT_OUTPUT_FILE = "bib.bib"


@dataclass
class Config:
    """Runtime configuration for citation resolution and BibTeX formatting."""

    scix_api_key: str | None = None
    inspire_api_key: str | None = None
    inspire_base_url: str = DEFAULT_INSPIRE_API_URL
    inspire_web_url: str = DEFAULT_INSPIRE_WEB_URL
    scix_base_url: str = DEFAULT_SCIX_API_URL
    output_file: str = DEFAULT_OUTPUT_FILE
    max_authors: int = 10
    arxiv_only_as_misc: bool = True
    exclude_scix_abstract: bool = True
    similarity_threshold: float = 0.65
    timeout: float = 20.0
    deduplicate: bool = True
    config_path: Path | None = None


def default_config_search_paths() -> list[Path]:
    """Return default locations searched when --config is not specified."""
    paths = [
        Path.cwd() / "config.toml",
        Path.cwd() / "inspire_bib.toml",
    ]
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        paths.append(Path(xdg_config) / "inspire_bib" / "config.toml")
    paths.append(Path.home() / ".config" / "inspire_bib" / "config.toml")
    return paths


def _read_config_file(path: Path) -> dict[str, Any]:
    """Load a TOML or JSON config file into a nested dict."""
    suffix = path.suffix.lower()
    raw_bytes = path.read_bytes()
    if suffix == ".json":
        data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Config file {path} must contain a JSON object.")
        return data
    return tomllib.loads(raw_bytes.decode("utf-8"))


def _flatten_config(data: dict[str, Any]) -> dict[str, Any]:
    """Support both sectioned TOML ([api_keys], [endpoints], ...) and flat keys."""
    flat: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            for subkey, subval in value.items():
                flat[subkey] = subval
        else:
            flat[key] = value
    return flat


def _clean_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def load_config(
    config_path: str | Path | None = None,
    *,
    scix_api_key: str | None = None,
    inspire_api_key: str | None = None,
    inspire_base_url: str | None = None,
    inspire_web_url: str | None = None,
    scix_base_url: str | None = None,
    output_file: str | None = None,
    max_authors: int | None = None,
    arxiv_only_as_misc: bool | None = None,
    exclude_scix_abstract: bool | None = None,
    similarity_threshold: float | None = None,
    timeout: float | None = None,
    deduplicate: bool | None = None,
    use_env: bool = True,
) -> Config:
    """Load configuration from file, environment variables, and explicit overrides."""
    resolved_path: Path | None = None
    file_values: dict[str, Any] = {}

    if config_path is not None:
        candidate = Path(config_path).expanduser()
        if not candidate.exists():
            raise FileNotFoundError(f"Config file not found: {candidate}")
        resolved_path = candidate
        file_values = _flatten_config(_read_config_file(candidate))
    else:
        for candidate in default_config_search_paths():
            if candidate.is_file():
                resolved_path = candidate
                file_values = _flatten_config(_read_config_file(candidate))
                break

    cfg = Config(config_path=resolved_path)

    # Layer 1: config file values
    if "scix_api_key" in file_values:
        cfg.scix_api_key = _clean_optional_str(file_values["scix_api_key"])
    elif "ads_api_key" in file_values:
        cfg.scix_api_key = _clean_optional_str(file_values["ads_api_key"])

    if "inspire_api_key" in file_values:
        cfg.inspire_api_key = _clean_optional_str(file_values["inspire_api_key"])

    if "inspire_base_url" in file_values and file_values["inspire_base_url"]:
        cfg.inspire_base_url = str(file_values["inspire_base_url"]).rstrip("/")
    if "inspire_web_url" in file_values and file_values["inspire_web_url"]:
        cfg.inspire_web_url = str(file_values["inspire_web_url"]).rstrip("/")
    if "scix_base_url" in file_values and file_values["scix_base_url"]:
        cfg.scix_base_url = str(file_values["scix_base_url"]).rstrip("/")

    if "output_file" in file_values and file_values["output_file"]:
        cfg.output_file = str(file_values["output_file"]).strip()
    elif "default_bib_file" in file_values and file_values["default_bib_file"]:
        cfg.output_file = str(file_values["default_bib_file"]).strip()
    elif "default_output_file" in file_values and file_values["default_output_file"]:
        cfg.output_file = str(file_values["default_output_file"]).strip()

    if "max_authors" in file_values and file_values["max_authors"] is not None:
        cfg.max_authors = int(file_values["max_authors"])
    if "arxiv_only_as_misc" in file_values and file_values["arxiv_only_as_misc"] is not None:
        cfg.arxiv_only_as_misc = bool(file_values["arxiv_only_as_misc"])
    if "exclude_scix_abstract" in file_values and file_values["exclude_scix_abstract"] is not None:
        cfg.exclude_scix_abstract = bool(file_values["exclude_scix_abstract"])
    if "similarity_threshold" in file_values and file_values["similarity_threshold"] is not None:
        cfg.similarity_threshold = float(file_values["similarity_threshold"])
    if "timeout" in file_values and file_values["timeout"] is not None:
        cfg.timeout = float(file_values["timeout"])
    if "deduplicate" in file_values and file_values["deduplicate"] is not None:
        cfg.deduplicate = bool(file_values["deduplicate"])

    # Layer 2: environment variables
    if use_env:
        env_scix = (
            os.environ.get("SCIX_API_KEY")
            or os.environ.get("ADS_API_KEY")
            or os.environ.get("ADS_DEV_KEY")
        )
        if env_scix and env_scix.strip():
            cfg.scix_api_key = env_scix.strip()

        env_inspire = os.environ.get("INSPIRE_API_KEY")
        if env_inspire and env_inspire.strip():
            cfg.inspire_api_key = env_inspire.strip()

        env_output = os.environ.get("INSPIRE_BIB_OUTPUT")
        if env_output and env_output.strip():
            cfg.output_file = env_output.strip()

    # Layer 3: explicit overrides (e.g. CLI arguments)
    if scix_api_key is not None:
        cfg.scix_api_key = _clean_optional_str(scix_api_key)
    if inspire_api_key is not None:
        cfg.inspire_api_key = _clean_optional_str(inspire_api_key)
    if inspire_base_url is not None:
        cfg.inspire_base_url = inspire_base_url.rstrip("/")
    if inspire_web_url is not None:
        cfg.inspire_web_url = inspire_web_url.rstrip("/")
    if scix_base_url is not None:
        cfg.scix_base_url = scix_base_url.rstrip("/")
    if output_file is not None and output_file.strip():
        cfg.output_file = output_file.strip()
    if max_authors is not None:
        cfg.max_authors = int(max_authors)
    if arxiv_only_as_misc is not None:
        cfg.arxiv_only_as_misc = bool(arxiv_only_as_misc)
    if exclude_scix_abstract is not None:
        cfg.exclude_scix_abstract = bool(exclude_scix_abstract)
    if similarity_threshold is not None:
        cfg.similarity_threshold = float(similarity_threshold)
    if timeout is not None:
        cfg.timeout = float(timeout)
    if deduplicate is not None:
        cfg.deduplicate = bool(deduplicate)

    return cfg


STARTER_CONFIG_TOML = """# Configuration for inspire_bib
# Command-line flags always override values in this file.

[api_keys]
# Get a SciX / NASA ADS API token at: https://scixplorer.org (Account -> Settings -> API Token)
scix_api_key = ""
# Optional (INSPIRE-HEP REST API is public for read-only requests)
inspire_api_key = ""

[endpoints]
inspire_base_url = "https://inspirehep.net/api"
inspire_web_url = "https://inspirehep.net"
scix_base_url = "https://api.adsabs.harvard.edu/v1"

[output]
# Default BibTeX file to create/update when -o/--output is not passed on the CLI
output_file = "bib.bib"

[formatting]
max_authors = 10
arxiv_only_as_misc = true
exclude_scix_abstract = true

[matching]
similarity_threshold = 0.65
timeout = 20.0
"""


def write_starter_config(destination: str | Path, *, overwrite: bool = False) -> Path:
    """Write a starter TOML config file to `destination`."""
    dest = Path(destination).expanduser()
    if dest.exists() and not overwrite:
        raise FileExistsError(f"Config file already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(STARTER_CONFIG_TOML, encoding="utf-8")
    return dest
