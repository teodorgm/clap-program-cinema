#!/usr/bin/env python3
"""Discover Cinema City Bucharest price PDFs from cinema pages, extract ticket
prices into cinemacity_prices.json, and track PDF URL / SHA-256 changes.
"""
import argparse
import hashlib
import io
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

try:
    import pdfplumber
except ImportError:
    pdfplumber = None

import cinemacity

OUT = Path(__file__).resolve().parent / "cinemacity_prices.json"
BASE_URL = "https://www.cinemacity.ro"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

# Fallback cinema pages & PDFs in case the Cinema City API/HTML is temporarily unreachable.
FALLBACK_CINEMAS = {
    "1806": {
        "name": "AFI Cotroceni",
        "cinema_url": f"{BASE_URL}/cinemas/bucuresti-afi",
        "pdf_url": f"{BASE_URL}/magnoliaPublic/dam/jcr:4157db3d-9361-425a-888f-2a69534e2df7",
    },
    "1818": {
        "name": "Mega Mall",
        "cinema_url": f"{BASE_URL}/cinemas/bucuresti-mega-mall",
        "pdf_url": f"{BASE_URL}/magnoliaPublic/dam/jcr:5862bf54-e64a-4330-8dce-1d3449f4da90",
    },
    "1824": {
        "name": "Park Lake",
        "cinema_url": f"{BASE_URL}/cinemas/bucuresti-park-lake",
        "pdf_url": f"{BASE_URL}/magnoliaPublic/dam/jcr:d9ec8b86-e8c1-47fc-a251-59a0641728be",
    },
    "1807": {
        "name": "Sun Plaza",
        "cinema_url": f"{BASE_URL}/cinemas/bucuresti-sun-plaza",
        "pdf_url": f"{BASE_URL}/magnoliaPublic/dam/jcr:e860c0e4-cae9-43c0-922c-d88c128c1e16",
    },
}

PDF_LINK_RE = re.compile(
    r'<a\b[^>]*href=["\']([^"\']*?/magnoliaPublic/dam/jcr:[^"\']+)["\'][^>]*class=["\'][^"\']*\bfile-pdf\b[^"\']*["\']'
    r'|<a\b[^>]*class=["\'][^"\']*\bfile-pdf\b[^"\']*["\'][^>]*href=["\']([^"\']*?/magnoliaPublic/dam/jcr:[^"\']+)["\']',
    re.I,
)
NUM_RE = re.compile(r"^\d+(?:[.,]\d+)?$")


def _fetch_bytes(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))


def _num(s):
    f = float(str(s).replace(",", ".").strip())
    return int(f) if f == int(f) else f


def discover_cinema_pdfs():
    """Return dict {cid: {name, cinema_url, pdf_url}} for Bucharest Cinema City venues."""
    venues = {}
    try:
        cins = cinemacity.get_json(f"cinemas/with-event/until/{cinemacity.until()}?attr=&lang=ro_RO")["body"]["cinemas"]
        for c in cins:
            if c.get("groupId") == "bucuresti":
                cid = str(c["id"])
                name = re.sub(r"^București\s+", "", c.get("displayName", cid)).strip()
                venues[cid] = {
                    "name": name,
                    "cinema_url": c.get("link") or FALLBACK_CINEMAS.get(cid, {}).get("cinema_url"),
                    "pdf_url": None,
                }
    except Exception as e:
        print(f"Warning: could not query Cinema City API ({e!r}), using fallback cinema list")

    if not venues:
        venues = {k: dict(v) for k, v in FALLBACK_CINEMAS.items()}

    for cid, info in venues.items():
        cinema_url = info.get("cinema_url")
        if cinema_url:
            try:
                page_html = _fetch_bytes(cinema_url).decode("utf-8", "replace")
                m = PDF_LINK_RE.search(page_html)
                if m:
                    href = m.group(1) or m.group(2)
                    info["pdf_url"] = href if href.startswith("http") else BASE_URL + href
            except Exception as e:
                print(f"Warning: failed to inspect {cinema_url} for {cid}: {e!r}")
        if not info.get("pdf_url") and cid in FALLBACK_CINEMAS:
            info["pdf_url"] = FALLBACK_CINEMAS[cid]["pdf_url"]

    return venues


def _cluster_rows(words, y_tol=40):
    """Group pdfplumber words into visual horizontal rows sorted top-to-bottom."""
    clusters = []
    for w in sorted(words, key=lambda x: (x["top"], x["x0"])):
        if clusters and abs(w["top"] - clusters[-1]["y"]) <= y_tol:
            clusters[-1]["items"].append(w)
        else:
            clusters.append({"y": w["top"], "items": [w]})
    rows = []
    for c in clusters:
        items = sorted(c["items"], key=lambda x: x["x0"])
        rows.append((c["y"], items, " ".join(x["text"] for x in items)))
    return rows


def _detect_matrix_format(full_text):
    """Identify matrix format ('std', 'imax', '4dx', 'vip') for pages with CATEGORIA A B C tables."""
    up = full_text.upper()
    if "ALL INCLUSIVE" in up or "LIGHT 2D" in up or "VIP" in up:
        return "vip"
    if "IMAX" in up:
        return "imax"
    if "4DX" in up:
        return "4dx"
    if "FILM 2D" in up:
        return "std"
    if "2D" in up and "3D" in up and ("ALTERNATIV" in up or "AVANPREMIER" in up):
        # Mega Mall's 4DX logo is vector artwork without text, leaving only '2D 3D'
        return "4dx"
    return None


def _parse_matrix_page(rows, fmt, prices_out, alt_out):
    """Parse a standard/IMAX/4DX/VIP 6-column (2D A/B/C, 3D A/B/C) price table page."""
    k2 = "2d" if fmt == "std" else f"{fmt}_2d"
    k3 = "3d" if fmt == "std" else f"{fmt}_3d"

    for _, items, line in rows:
        nums = [_num(w["text"]) for w in items if NUM_RE.match(w["text"])]
        if len(nums) != 6:
            continue
        label = " ".join(w["text"] for w in items if not NUM_RE.match(w["text"])).upper()
        # Note: table columns are ordered A (max), B (mid), C (min) for 2D then 3D.
        r2 = {"min": min(nums[:3]), "max": max(nums[:3])}
        r3 = {"min": min(nums[3:6]), "max": max(nums[3:6])}

        if "ALTERNATIV" in label:
            alt_out[k2] = {"adult": r2}
            alt_out[k3] = {"adult": r3}
        elif "AVANPREMIER" in label:
            prices_out.setdefault(k2, {})["preview"] = r2
            prices_out.setdefault(k3, {})["preview"] = r3
        elif "ADULT" in label or label.strip() in ("BILET", "BILET VIP"):
            prices_out.setdefault(k2, {})["adult"] = r2
            prices_out.setdefault(k3, {})["adult"] = r3
        elif "PENSIONAR" in label or "STUDENT" in label or "ELEV" in label:
            prices_out.setdefault(k2, {})["student"] = r2
            prices_out.setdefault(k2, {})["pensioner"] = r2
            prices_out.setdefault(k3, {})["student"] = r3
            prices_out.setdefault(k3, {})["pensioner"] = r3
        elif "COPIL" in label:
            prices_out.setdefault(k2, {})["child"] = r2
            prices_out.setdefault(k3, {})["child"] = r3
        elif "DIZABILIT" in label:
            prices_out.setdefault(k2, {})["disability"] = r2
            prices_out.setdefault(k3, {})["disability"] = r3


def _parse_tuesday_and_family_page(rows, special_days_out, family_out):
    """Parse Cinemarți (Tuesday flat prices) and Family bundle rows."""
    tue_nums = []
    for _, items, line in rows:
        up = line.upper()
        if "FAMILY" in up or "ADULŢII" in up or "ADULTII" in up:
            break
        for w in items:
            if NUM_RE.match(w["text"]):
                tue_nums.append((w["x0"], w["top"], _num(w["text"])))

    # Tuesday section has 21,9 (left, 2D) and 23,9 / 29,9 (right, 3D ticket / 3D + glasses)
    if tue_nums:
        vals = sorted(tue_nums, key=lambda t: t[0])
        if len(vals) >= 1:
            p2d = vals[0][2]
            special_days_out.setdefault("tuesday", {})["2d"] = {
                "adult": {"min": p2d, "max": p2d},
                "student": {"min": p2d, "max": p2d},
                "pensioner": {"min": p2d, "max": p2d},
                "child": {"min": p2d, "max": p2d},
            }
        if len(vals) >= 2:
            p3d = vals[1][2]
            entry_3d = {
                "adult": {"min": p3d, "max": p3d},
                "student": {"min": p3d, "max": p3d},
                "pensioner": {"min": p3d, "max": p3d},
                "child": {"min": p3d, "max": p3d},
            }
            if len(vals) >= 3:
                entry_3d["glasses_total"] = vals[2][2]
            special_days_out.setdefault("tuesday", {})["3d"] = entry_3d

    # Family rows: 6-number sequence may be clustered into the same row as "FAMILY N" or the next row
    pending_fam = None
    for _, items, line in rows:
        fm = re.search(r"FAMILY\s+(\d+)", line, re.I)
        if fm:
            pending_fam = f"family_{fm.group(1)}"
        if pending_fam:
            nums = [_num(w["text"]) for w in items if NUM_RE.match(w["text"])]
            if len(nums) >= 6:
                # Take the 6 numbers matching the A/B/C 2D + A/B/C 3D columns (at the end if "FAMILY N" matched)
                vals6 = nums[-6:]
                family_out[pending_fam] = {
                    "2d": {"min": min(vals6[:3]), "max": max(vals6[:3])},
                    "3d": {"min": min(vals6[3:6]), "max": max(vals6[3:6])},
                }
                pending_fam = None


def parse_pdf_bytes(pdf_bytes):
    """Extract structured Cinema City pricing tables from a PDF binary."""
    if pdfplumber is None:
        raise RuntimeError("pdfplumber is required to parse Cinema City PDFs (pip install pdfplumber)")

    prices = {}
    special_days = {}
    alt_content = {}
    family = {}

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for pg in pdf.pages:
            text = pg.extract_text() or ""
            rows = _cluster_rows(pg.extract_words())
            up = text.upper()
            if "CATEGORIA" in up and "FAMILY" not in up:
                fmt = _detect_matrix_format(text)
                if fmt:
                    _parse_matrix_page(rows, fmt, prices, alt_content)
            elif "FAMILY" in up or "SERVICIU 3D" in up:
                _parse_tuesday_and_family_page(rows, special_days, family)

    return {
        "prices": prices,
        "special_days": special_days,
        "alternative_content": alt_content,
        "family": family,
    }


def load_existing(path=OUT):
    if path.exists():
        try:
            return json.loads(path.read_text("utf-8"))
        except Exception:
            pass
    return {}


def update_prices(check_only=False, force=False, out_path=OUT):
    """Fetch Cinema City PDFs, detect changes by URL/SHA-256, and update JSON."""
    existing = load_existing(out_path)
    venues = discover_cinema_pdfs()
    updated_data = {}
    changed = []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    for cid, info in sorted(venues.items()):
        pdf_url = info.get("pdf_url")
        if not pdf_url:
            print(f"⚠ {info['name']} ({cid}): no PDF URL found")
            if cid in existing:
                updated_data[cid] = existing[cid]
            continue

        pdf_bytes = _fetch_bytes(pdf_url)
        pdf_hash = hashlib.sha256(pdf_bytes).hexdigest()
        prev = existing.get(cid, {})
        same = (
            not force
            and prev.get("pdf_hash") == pdf_hash
            and prev.get("pdf_url") == pdf_url
            and prev.get("prices")
        )

        if same:
            print(f"✓ {info['name']} ({cid}) PDF - unchanged")
            updated_data[cid] = prev
            continue

        reason = "new" if not prev else ("URL & hash changed" if prev.get("pdf_url") != pdf_url else "PDF modified")
        changed.append((cid, info["name"], reason))
        print(f"⚠ {info['name']} ({cid}) PDF - {reason}!")

        if check_only:
            updated_data[cid] = prev
            continue

        parsed = parse_pdf_bytes(pdf_bytes)
        updated_data[cid] = {
            "name": info["name"],
            "cinema_url": info["cinema_url"],
            "pdf_url": pdf_url,
            "pdf_hash": pdf_hash,
            "updated": now,
            **parsed,
        }

    if not check_only and (changed or not out_path.exists()):
        out_path.write_text(json.dumps(updated_data, ensure_ascii=False, indent=2) + "\n", "utf-8")
        print(f"Saved {out_path} ({len(updated_data)} cinemas)")

    return changed, updated_data


def main():
    parser = argparse.ArgumentParser(description="Extract and update Cinema City ticket prices from PDFs.")
    parser.add_argument("--check", action="store_true", help="Only check for PDF changes without writing JSON.")
    parser.add_argument("--force", action="store_true", help="Re-parse all PDFs even if hashes match.")
    args = parser.parse_args()

    changed, _ = update_prices(check_only=args.check, force=args.force)
    if args.check and changed:
        sys.exit(2)


if __name__ == "__main__":
    main()
