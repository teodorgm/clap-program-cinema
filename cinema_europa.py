#!/usr/bin/env python3
"""Cinema Europa (Bucharest): reads schedule from cinemaeuropa.ro/program.php
and ticket tariffs from bilete.cinemaeuropa.ro event pages.
"""
import html as htmllib
import json
import re
import time
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except (ImportError, ModuleNotFoundError):
    class ZoneInfo:  # fallback when tzdata is unavailable
        def __init__(self, name):
            self.name = name
            self.offset = timezone(timedelta(hours=2))

        def __repr__(self):
            return f"ZoneInfo({self.name})"


PROGRAM_URL = "https://cinemaeuropa.ro/program.php"
HOME_URL = "https://cinemaeuropa.ro/"
CINEMA_KEY = "europa"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

MONTH_NAMES = (
    "ianuarie|februarie|martie|aprilie|mai|iunie|iulie|august|septembrie|octombrie|noiembrie|decembrie"
)
DATE_SUFFIX_RE = re.compile(rf"\s*[-–—]\s*\d{{1,2}}\s+(?:{MONTH_NAMES})\b\.?\s*$", re.I)
PREFIX_NOTE_RE = re.compile(
    r"^(Avanpremier[ăa]|Premier[ăa]|Preview|Proiec[tț]ie\s+special[ăa]|Cine-?concert|Film\s+concert)\s*(?:[:\-–—]\s*|\s+)",
    re.I,
)
TARIFF_RE = re.compile(
    r'<div\b[^>]*data-is-tariff=["\']1["\'][^>]*>',
    re.I,
)
ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)=("([^"]*)"|\'([^\']*)\')')
LD_JSON_RE = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)


def _today_ro():
    try:
        return datetime.now(ZoneInfo("Europe/Bucharest")).date().isoformat()
    except Exception:
        return datetime.now(timezone(timedelta(hours=2))).date().isoformat()


def _fetch(url, accept="text/html,*/*;q=0.8", tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": UA, "Accept": accept, "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8"},
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))


def _num(v):
    if v is None or v == "":
        return None
    f = float(str(v).replace(",", ".").strip())
    return int(f) if f == int(f) else f


def _slug(s):
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:48] or "film"


def _make_id(date_iso, time_str, title):
    return f"{CINEMA_KEY}-{date_iso.replace('-', '')}-{time_str.replace(':', '')}-{_slug(title)}"


def _clean_single_title(raw_title, ev_note=None, tags=None):
    """Strip event prefixes/date suffixes from single-film titles and build a clean note."""
    title = htmllib.unescape((raw_title or "").strip())
    title = DATE_SUFFIX_RE.sub("", title).strip()

    notes = []
    m = PREFIX_NOTE_RE.match(title)
    if m:
        prefix = m.group(1).strip()
        low = prefix.lower()
        if low.startswith("avanpremier"):
            notes.append("Avanpremieră")
        elif low.startswith("premier"):
            notes.append("Premieră")
        elif low.startswith("preview"):
            notes.append("Preview")
        else:
            notes.append(prefix[0].upper() + prefix[1:])
        title = title[m.end():].strip()

    if tags and "unica" in tags and not notes:
        notes.append("Proiecție unică")

    if isinstance(ev_note, dict):
        extra = (ev_note.get("ro") or ev_note.get("en") or "").strip()
        if extra:
            notes.append(extra)
    elif isinstance(ev_note, str) and ev_note.strip():
        notes.append(ev_note.strip())

    note = " · ".join(notes) if notes else None
    return title, note


def _parse_info(info):
    """Extract (year, age) from lineup info strings like '2004, 12+'."""
    if not info:
        return None, None
    ym = re.search(r"\b(19\d{2}|20\d{2})\b", info)
    am = re.search(r"(?<![A-Za-z0-9])(\d{1,2}\+|AG|AP-?12|N-?15|IM-?18)(?![A-Za-z0-9])", info, re.I)
    year = int(ym.group(1)) if ym else None
    age = am.group(1).upper() if am else None
    return year, age


def _prices_from_program(p):
    """Map program.php event.prices dict into CLAP's prices schema."""
    if not isinstance(p, dict):
        return {}
    out = {}
    full = _num(p.get("full"))
    if full and full > 0:
        out["adult"] = full
    red = _num(p.get("reduced"))
    if red and red > 0:
        rf = (p.get("reduced_for") or "").lower()
        matched = False
        if "elev" in rf or "student" in rf:
            out["student"] = red
            matched = True
        if "pensionar" in rf:
            out["pensioner"] = red
            matched = True
        if "copil" in rf:
            out["child"] = red
            matched = True
        if not matched:
            out["student"] = red
            out["pensioner"] = red
    return out


def _map_tariff(name, price, prices):
    """Assign a single ticket tariff row into prices dict."""
    if not price or price <= 0:
        return
    low = name.lower()
    # Skip multi-day passes, bundles, and vouchers
    if re.search(r"\b(abonament|pass|pachet|voucher)\b", low):
        return
    if "adult" in low and "copil" in low:
        prices.setdefault("family", price)
        return
    matched = False
    if "elev" in low or "student" in low:
        prices.setdefault("student", price)
        matched = True
    if "pensionar" in low:
        prices.setdefault("pensioner", price)
        matched = True
    if "copil" in low:
        prices.setdefault("child", price)
        matched = True
    if not matched:
        if "redus" in low:
            prices.setdefault("student", price)
            prices.setdefault("pensioner", price)
        else:
            prices.setdefault("adult", price)


def _parse_ticket_page(page_html):
    """Extract ticket prices and description from a bilete.cinemaeuropa.ro event page."""
    prices = {}
    for m in TARIFF_RE.finditer(page_html):
        attrs = {}
        for am in ATTR_RE.finditer(m.group(0)):
            attrs[am.group(1).lower()] = htmllib.unescape(am.group(3) if am.group(3) is not None else am.group(4))
        name = (attrs.get("data-tariff-name") or "").strip()
        price = _num(attrs.get("data-tariff-sell-price"))
        if name and price is not None:
            _map_tariff(name, price, prices)

    desc = None
    for raw_ld in LD_JSON_RE.findall(page_html):
        try:
            obj = json.loads(raw_ld)
        except Exception:
            continue
        objs = obj if isinstance(obj, list) else [obj]
        for item in objs:
            if isinstance(item, dict) and item.get("@type") == "Event" and item.get("description"):
                text = re.sub(r"\s+", " ", htmllib.unescape(str(item["description"]))).strip()
                if text:
                    desc = text[:500]
                    break
        if desc:
            break

    return prices, desc


def _parse_home_jsonld(home_html):
    """Fallback parser using Schema.org ScreeningEvent JSON-LD on cinemaeuropa.ro."""
    events = []
    for raw_ld in LD_JSON_RE.findall(home_html):
        try:
            obj = json.loads(raw_ld)
        except Exception:
            continue
        graph = obj.get("@graph") if isinstance(obj, dict) else None
        if not isinstance(graph, list):
            continue
        for ev in graph:
            if not isinstance(ev, dict) or ev.get("@type") != "ScreeningEvent":
                continue
            subs = ev.get("subEvent")
            offer_price = _num((ev.get("offers") or {}).get("price"))
            img = (ev.get("image") or [None])[0] if isinstance(ev.get("image"), list) else ev.get("image")
            if isinstance(subs, list) and subs:
                by_day = {}
                for sub in subs:
                    sdt = str(sub.get("startDate") or "")
                    if len(sdt) < 16 or "T" not in sdt:
                        continue
                    d_iso, t_hm = sdt[:10], sdt[11:16]
                    film_name = (sub.get("workPresented") or {}).get("name") or sub.get("name") or ""
                    by_day.setdefault(d_iso, []).append({
                        "time": t_hm,
                        "film": film_name,
                        "url": sub.get("url") or ev.get("url"),
                        "sold_out": "SoldOut" in str((sub.get("offers") or {}).get("availability") or ""),
                    })
                lineup = [{"date": d, "films": fs} for d, fs in sorted(by_day.items())]
                events.append({
                    "title": ev.get("name") or "",
                    "url": ev.get("url"),
                    "image": img,
                    "lineup": lineup,
                    "prices": {"full": offer_price} if offer_price else {},
                    "sold_out": "SoldOut" in str((ev.get("offers") or {}).get("availability") or ""),
                })
            else:
                sdt = str(ev.get("startDate") or "")
                if len(sdt) < 16 or "T" not in sdt:
                    continue
                events.append({
                    "title": ev.get("name") or "",
                    "url": ev.get("url"),
                    "start": sdt[:10],
                    "time": sdt[11:16],
                    "image": img,
                    "sold_out": "SoldOut" in str((ev.get("offers") or {}).get("availability") or ""),
                    "prices": {"full": offer_price} if offer_price else {},
                })
    return events


def _screening(date_iso, time_str, title, url, book=None, note=None, prices=None,
               status="ok", poster=None, year=None, age=None, desc=None):
    return {
        "id": _make_id(date_iso, time_str, title),
        "cinema": CINEMA_KEY,
        "date": date_iso,
        "time": time_str,
        "title": title,
        "age": age,
        "note": note,
        "audio": [],
        "subs": [],
        "dubbed": False,
        "tech": [],
        "prices": prices or {},
        "box": {},
        "status": status,
        "url": url,
        "book": book or url,
        "hall": None,
        "poster": poster,
        "desc": desc,
        "year": year,
        "runtime": None,
        "directors": [],
    }


def scrape_cinema_europa():
    """Return (screenings, stats) for Cinema Europa."""
    stats = {"ok": False, "count": 0, "events": 0, "ticket_pages": 0, "error": None, "source": "program.php"}
    today_ro = _today_ro()
    items = {}
    ticket_cache = {}

    try:
        try:
            raw = _fetch(PROGRAM_URL, accept="application/json")
            payload = json.loads(raw)
            events = payload.get("events") if isinstance(payload, dict) else None
            if not isinstance(events, list):
                raise ValueError("Invalid program.php payload")
        except Exception as e_prog:
            # Fallback to JSON-LD embedded on cinemaeuropa.ro homepage
            stats["source"] = "home_jsonld"
            home_html = _fetch(HOME_URL)
            events = _parse_home_jsonld(home_html)
            if not events:
                raise RuntimeError(f"program.php ({e_prog!r}) and homepage JSON-LD both failed")

        stats["events"] = len(events)

        def get_ticket_details(url):
            if not url or "bilete." not in url and "iabilet.ro" not in url:
                return {}, None
            if url not in ticket_cache:
                try:
                    page = _fetch(url)
                    ticket_cache[url] = _parse_ticket_page(page)
                    stats["ticket_pages"] += 1
                    time.sleep(0.25)
                except Exception:
                    ticket_cache[url] = ({}, None)
            return ticket_cache[url]

        for ev in events:
            if not isinstance(ev, dict) or ev.get("grup"):
                continue
            ev_url = ev.get("url") or HOME_URL
            ev_poster = ev.get("poster") or ev.get("image")
            ev_prices = _prices_from_program(ev.get("prices"))
            ev_sold = bool(ev.get("sold_out")) or (ev.get("tickets") is False)
            lineup = ev.get("lineup")

            if isinstance(lineup, list) and lineup:
                ev_note = (ev.get("title") or "").strip() or None
                for day_grp in lineup:
                    date_iso = (day_grp.get("date") or "").strip()
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_iso) or date_iso < today_ro:
                        continue
                    for f in day_grp.get("films") or []:
                        title = htmllib.unescape((f.get("film") or "").strip())
                        time_str = (f.get("time") or "").strip()
                        if not title or not re.fullmatch(r"\d{1,2}:\d{2}", time_str):
                            continue
                        hh, mm = time_str.split(":")
                        time_norm = f"{int(hh):02d}:{mm}"
                        year, age = _parse_info(f.get("info"))
                        film_url = f.get("url") or ev_url
                        sold = ev_sold or bool(f.get("sold_out"))
                        s = _screening(
                            date_iso=date_iso,
                            time_str=time_norm,
                            title=title,
                            url=film_url,
                            book=film_url,
                            note=ev_note,
                            prices=dict(ev_prices),
                            status="sold_out" if sold else "ok",
                            poster=ev_poster,
                            year=year,
                            age=age,
                        )
                        items[s["id"]] = s
            else:
                date_iso = (ev.get("start") or "").strip()
                time_str = (ev.get("time") or "").strip()
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_iso) or date_iso < today_ro:
                    continue
                if not re.fullmatch(r"\d{1,2}:\d{2}", time_str):
                    continue
                hh, mm = time_str.split(":")
                time_norm = f"{int(hh):02d}:{mm}"
                title, note = _clean_single_title(ev.get("title"), ev.get("note"), ev.get("tags"))
                if not title:
                    continue
                prices = dict(ev_prices)
                desc = None
                if not prices or ev_url:
                    t_prices, t_desc = get_ticket_details(ev_url)
                    if not prices:
                        prices = t_prices
                    desc = t_desc
                s = _screening(
                    date_iso=date_iso,
                    time_str=time_norm,
                    title=title,
                    url=ev_url,
                    book=ev_url,
                    note=note,
                    prices=prices,
                    status="sold_out" if ev_sold else "ok",
                    poster=ev_poster,
                    desc=desc,
                )
                items[s["id"]] = s

        stats["count"] = len(items)
        stats["ok"] = len(items) > 0
        if not stats["ok"]:
            stats["error"] = "no upcoming screenings found"
    except Exception as e:
        stats["error"] = repr(e)
        raise

    print(
        f"  Cinema Europa ({stats['source']}): {stats['count']} proiecții din {stats['events']} evenimente, "
        f"{stats['ticket_pages']} pagini bilete"
    )
    return list(items.values()), stats


if __name__ == "__main__":
    screenings, st = scrape_cinema_europa()
    print("Stats:", st)
    for item in screenings[:5]:
        print(item)
