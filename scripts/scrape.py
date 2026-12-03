#!/usr/bin/env python3
"""Entry point: scrape legal documents for all orgs in domains.toml."""
import sys
from pathlib import Path

if sys.version_info < (3, 13):
    sys.exit("error: Legal Lizard requires Python >= 3.13 "
             f"(found {sys.version.split()[0]})")

sys.path.insert(0, str(Path(__file__).resolve().parent))

from legal_lizard.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
