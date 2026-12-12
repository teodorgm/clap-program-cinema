#!/usr/bin/env python3
"""Cinema City România (București): citește API-ul public JSON al site-ului.

Formatul răspunsurilor a fost verificat pentru un cinema (film-events/in-cinema/{id}/at-date/{data});
restul câmpurilor (ex. sold out) sunt tratate defensiv și jurnalul arată cheile necunoscute.
"""
import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

# Fallback pentru ZoneInfo când tzdata nu e instalat
try:
    from zoneinfo import ZoneInfo
except (ImportError, ModuleNotFoundError):
    # Folosim offset fix UTC+2 (EET - Eastern European Time pentru București)
    from datetime import timezone
    class ZoneInfo:
        def __init__(self, name):
            self.name = name
            # București e UTC+2 (EET) sau UTC+3 (EEST), folosim UTC+2 ca aproximare
            self.offset = timezone(timedelta(hours=2))
        def __repr__(self):
            return f"ZoneInfo({self.name})"

BASE = "https://www.cinemacity.ro/ro/data-api-service/v1/quickbook/10107/"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
DAYS = 30

SHORT = {"1806": "AFI", "1818": "Mega Mall", "1824": "Park Lake", "1807": "Sun Plaza"}
COLORS = ["#3b6fd6", "#4f9d4f", "#c9a227", "#6b7a8f", "#c0556b", "#2f9e8f"]
AGE = {"ag": "AG", "ap-12": "AP-12", "n-15": "N-15", "im-18": "IM-18"}
TECH = {"imax": "IMAX", "4dx": "4DX", "3d": "3D", "vip": "VIP", "vip-light": "VIP", "dolby-atmos": "Dolby Atmos", "laser-barco": "Barco laser", "infinity-vision": "Infinity Vision", "infinityvision": "Infinity Vision"}
FALLBACK = [{"id": i, "displayName": n} for i, n in (("1806", "București AFI Cotroceni"), ("1818", "București Mega Mall"),
                                                     ("1824", "București Park Lake"), ("1807", "București Sun Plaza"))]
PRICES_PATH = Path(__file__).resolve().parent / "cinemacity_prices.json"
HOLIDAYS = {"01-01", "01-02", "01-24", "05-01", "06-01", "08-15", "11-30", "12-01", "12-25", "12-26"}
ALTERNATIVE_CONTENT_ATTRS = {"event", "special-event"}
ALTERNATIVE_CONTENT_RE = re.compile(
    r"\bBTS\b|Trooper.*R[ăa]d[ăa]cini|\bConcert\b|\bLive\s+(?:Viewing|Performance|Broadcast)\b"
    r"|\b(?:Met\s+Opera|Royal\s+Opera|Opera\s+Live|Balet\s+Live|Bolshoi)\b"
    r"|\bExhibition\s+on\s+Screen\b|\bWorld\s+Tour\b",
    re.I,
)


def load_prices(path=PRICES_PATH):
    """Load extracted Cinema City price tables from JSON (returns {} if unavailable)."""
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except Exception:
        return {}


PRICES = load_prices()


def is_alternative_content(attrs, title):
    """Detect concerts, live broadcasts, and special event screenings."""
    if any(a in ALTERNATIVE_CONTENT_ATTRS for a in (attrs or [])):
        return True
    return bool(ALTERNATIVE_CONTENT_RE.search(title or ""))


def _fmt_range(entry):
    if not entry:
        return None
    lo, hi = entry.get("min"), entry.get("max")
    if lo is None or hi is None:
        return None
    return lo if lo == hi else f"{lo}-{hi}"


def compute_prices(cid, date_str, attrs, title):
    """Resolve price ranges for a Cinema City screening by venue, format, day, and content type."""
    cinema_data = PRICES.get(str(cid))
    if not cinema_data:
        return {}

    attr_set = set(attrs or [])
    dim = "3d" if "3d" in attr_set else "2d"
    if "vip" in attr_set or "vip-light" in attr_set:
        fmt = "vip"
    elif "imax" in attr_set:
        fmt = "imax"
    elif "4dx" in attr_set:
        fmt = "4dx"
    else:
        fmt = "std"
    fmt_key = dim if fmt == "std" else f"{fmt}_{dim}"

    is_tuesday = False
    try:
        d = date.fromisoformat(date_str)
        is_tuesday = d.weekday() == 1 and date_str[5:] not in HOLIDAYS
    except Exception:
        pass

    price_tables = cinema_data.get("prices", {})
    if is_alternative_content(attr_set, title):
        alt_table = cinema_data.get("alternative_content", {}).get(fmt_key) or price_tables.get(fmt_key, {})
        val = _fmt_range(alt_table.get("adult"))
        return {"adult": val} if val is not None else {}

    fmt_table = price_tables.get(fmt_key, {})
    if "preview" in attr_set and "preview" in fmt_table:
        val = _fmt_range(fmt_table["preview"])
        return {"adult": val} if val is not None else {}

    if is_tuesday and fmt == "std":
        tue_table = cinema_data.get("special_days", {}).get("tuesday", {}).get(dim, {})
        if tue_table:
            out = {}
            for k in ("adult", "student", "pensioner", "child"):
                val = _fmt_range(tue_table.get(k))
                if val is not None:
                    out[k] = val
            if out:
                return out

    out = {}
    for k in ("adult", "student", "pensioner", "child"):
        val = _fmt_range(fmt_table.get(k))
        if val is not None:
            out[k] = val
    return out


def get_json(path, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(BASE + path, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def until():
    try:
        today_ro = datetime.now(ZoneInfo("Europe/Bucharest")).date()
    except (ImportError, ModuleNotFoundError, Exception):
        # Fallback: folosim offset fix UTC+2
        from datetime import timezone
        today_ro = datetime.now(timezone(timedelta(hours=2))).date()
    return (today_ro + timedelta(days=DAYS)).isoformat()


def discover():
    """Cinemaurile din București, direct din API (apar automat și locațiile noi)."""
    try:
        cins = get_json(f"cinemas/with-event/until/{until()}?attr=&lang=ro_RO")["body"]["cinemas"]
        found = [c for c in cins if c.get("groupId") == "bucuresti"] or FALLBACK
    except Exception as e:
        print("Cinema City: nu am putut citi lista de cinemauri:", repr(e), "- folosesc lista fixă")
        found = FALLBACK
    out = []
    for n, c in enumerate(found):
        cid = str(c["id"])
        nm = re.sub(r"^București\s+", "", c.get("displayName", cid))
        out.append({"id": cid, "key": f"cc{cid}", "name": "Cinema City " + nm, "short": SHORT.get(cid, nm.split()[0]),
                    "color": COLORS[n % len(COLORS)]})
    return out


def scrape_cinema(c):
    cid = c["id"]
    stats = {"zile": 0, "evenimente": 0, "fara_film": 0}
    items, seen_keys = {}, set()
    dates = get_json(f"dates/in-cinema/{cid}/until/{until()}?attr=&lang=ro_RO")["body"].get("dates", [])
    for d in dates:
        body = get_json(f"film-events/in-cinema/{cid}/at-date/{d}?attr=&lang=ro_RO")["body"]
        films = {f["id"]: f for f in body.get("films", [])}
        stats["zile"] += 1
        for ev in body.get("events", []):
            stats["evenimente"] += 1
            seen_keys |= set(ev.keys())
            f = films.get(ev.get("filmId"))
            if not f:
                stats["fara_film"] += 1
                continue
            dt = ev.get("eventDateTime") or ""
            if len(dt) < 16:
                continue

            title = (f.get("name") or "").strip()
            rerel = False
            title_dub = False
            while True:
                if re.search(r"\s+re-?release$", title, re.I):
                    rerel = True
                    title = re.sub(r"\s+re-?release$", "", title, flags=re.I).strip()
                elif re.search(r"\s+dub$", title, re.I):
                    title_dub = True
                    title = re.sub(r"\s+dub$", "", title, flags=re.I).strip()
                else:
                    break

            attrs = ev.get("attributeIds") or f.get("attributeIds") or []
            lang = ev.get("languages") or f.get("languages") or {}
            dubbed = bool(lang.get("dubbed")) or "dubbed" in attrs or title_dub
            audio_src = lang.get("dubbed") if dubbed else lang.get("original")
            audio = [x.upper() for x in (audio_src or [])]
            sold = bool(ev.get("soldOut") or ev.get("isSoldOut"))

            date_str = ev.get("businessDay") or dt[:10]
            items[ev["id"]] = {
                "id": f"{c['key']}-{ev['id']}",
                "cinema": c["key"],
                "date": date_str,
                "time": dt[11:16],
                "title": title,
                "age": next((AGE[a] for a in attrs if a in AGE), None),
                "note": "Avanpremieră" if "preview" in attrs else ("Re-release" if rerel else None),
                "audio": audio,
                "subs": [x.upper() for x in lang.get("subtitles") or []],
                "dubbed": dubbed,
                "tech": [TECH[a] for a in attrs if a in TECH],
                "prices": compute_prices(cid, date_str, attrs, title),
                "box": {},
                "status": "sold_out" if sold else "ok",
                "url": ev.get("bookingRouterLaunchLink") or f.get("link"),
                "book": ev.get("bookingRouterLaunchLink") or ev.get("bookingLink"),
                "hall": ev.get("auditoriumTinyName") or ev.get("auditorium"),
                "poster": f.get("posterLink"),
                "year": f.get("releaseYear"),
                "runtime": f.get("length"),
            }
        time.sleep(0.6)
    known = {
        "id", "filmId", "cinemaId", "businessDay", "eventDateTime", "attributeIds", "languages",
        "bookingLink", "compositeBookingLink", "auditorium", "auditoriumTinyName", "availabilityRatio",
        "bookingRouterLaunchLink", "presentationCode", "soldOut",
    }
    print("  Cinema City: chei necunoscute în evenimente:", sorted(seen_keys - known) or "-")
    return list(items.values()), stats
