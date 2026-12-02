"""Allow running via `python -m inspire_bib`."""

import sys

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
