#!/usr/bin/env python3
"""Check Cinema City price PDFs for URL or content changes without modifying JSON."""
import sys

import extract_cinemacity_prices


def main():
    changed, _ = extract_cinemacity_prices.update_prices(check_only=True)
    if changed:
        print("\nModificări detectate! Rulează `python extract_cinemacity_prices.py` pentru actualizare.")
        sys.exit(2)


if __name__ == "__main__":
    main()
