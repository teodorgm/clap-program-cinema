#!/usr/bin/env python3
"""Completează docs/data/screenings.json: grupează titlurile aceluiași film, face cross-check
cu registrul CNC (titlu original, aka, an, durată, vârstă) și adaugă date TMDB
(titlu RO, titlu original, an, regie, poster), nota IMDb (din datasets IMDb) și, opțional, nota Letterboxd.

Fără TMDB_TOKEN sau cu token invalid, filmele rămân cu datele din scrapere/CNC, dar se comasează.
Corecții manuale: overrides.json (cheie = titlu normalizat din jurnal, valoare = id TMDB sau 0 = fără TMDB).
"""
import gzip
import html as htmllib
import io
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

import cnc

DATA = Path("docs/data/screenings.json")
CACHE = Path("docs/data/tmdb_cache.json")
OVERRIDES = Path("overrides.json")

TOKEN = os.environ.get("TMDB_TOKEN", "").strip().strip("\"'")
if TOKEN.lower().startswith("bearer "):
    TOKEN = TOKEN[7:].strip()
USE_LB = os.environ.get("LETTERBOXD", "").strip() == "1"

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/w185"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
YEAR = datetime.now().year

norm = cnc.norm

PREFIX_NOISE = re.compile(
    r"^(?:proiec[tț]ie\s+special[ăa]|avanpremier[ăa]|premier[ăa]|preview|cinemateca|retrospectiv[ăa]|"
    r"film\s+concert|cine-?concert)\s*[:\-–—]\s*",
    re.I,
)
INLINE_NOISE = re.compile(
    r"\b(?:proiec[tț]ie\s+special[ăa]|avanpremier[ăa]|premier[ăa]|preview|re-?release|"
    r"vers(?:iunea)?\.?\s*restaurat[ăa]|restaurat\s*4k|4k\s*restoration|dublat|subtitrat|"
    r"4dx|imax|3d|vip|dolby\s*atmos)\b|\((?:\d{4}\vert{}ro\vert{}en\vert{}fr\vert{}sub\vert{}dub\vert{}4k\vert{}3d)\)|\[(?:\d{4}\vert{}4k\vert{}3d\vert{}sub\vert{}dub)\]",
    re.I,
)
EVENT_TAIL = re.compile(
    r"\s*(?:\+|–|—|-)\s*(?:q\s*&\s*a|discu[tț]i[ie]|dezbatere|sesiune\s+q\s*&\s*a|"
    r"[îi]n\s+prezen[tț]a\s+echipei|cu\s+participarea.*|concert.*)$",
    re.I,
)
NON_MOVIE_EVENT = re.compile(
    r"\b(party|club|atelier|workshop|concert|lectur\w*|reading|seara|serata|dezbatere|discutie|stand\s*up|opera\s+live|balet\s+live)\b",
    re.I,
)
LATIN = re.compile(r"^[A-Za-z\u00C0-\u024F .'’\-]+$")
STOP = set(
    "aceasta acesta acest filmul filmului pentru care sunt este intr intre dintre dupa despre prin catre fiind "
    "viata poveste povestea tuturor acestui acestei their about which with from film story after before between "
    "where there would could should movie".split()
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def age_days(iso):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).days
    except Exception:
        return 999


def load(path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except Exception:
        return default


def api(path, **params):
    headers = {"accept": "application/json"}
    if re.fullmatch(r"[0-9a-fA-F]{32}", TOKEN):
        params["api_key"] = TOKEN
    else:
        headers["Authorization"] = f"Bearer {TOKEN}"
    url = f"{API}{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and i < 2:
                retry_after = int(e.headers.get("Retry-After") or 0)
                time.sleep(max(retry_after, 2 * (i + 1)))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if i < 2:
                time.sleep(2 * (i + 1))
                continue
            raise
    return {}


def extract_years_from_titles(titles):
    ys = []
    for t in titles:
        for m in re.findall(r"[\(\[]\s*((?:19\vert{}20)\d{2})\s*[\)\]]", t or ""):
            y = int(m)
            if 1900 <= y <= YEAR + 1 and y not in ys:
                ys.append(y)
    return ys


def clean_part(p):
    p = htmllib.unescape(p or "").strip()
    p = EVENT_TAIL.sub("", p).strip()
    while True:
        nxt = PREFIX_NOISE.sub("", p).strip()
        if nxt == p:
            break
        p = nxt
    p = INLINE_NOISE.sub(" ", p)
    p = re.sub(r"\s*[:\-–—|]+\s*$", "", p)
    p = re.sub(r"^\s*[:\-–—|]+\s*", "", p)
    return re.sub(r"\s+", " ", p).strip()


def parts(title):
    """Titlul spart la ' / ' sau ' | ', fără zgomot. Programele de scurtmetraje cu ' + ' nu se sparg."""
    t_no_tail = EVENT_TAIL.sub("", title or "").strip()
    if re.search(r"\s\+\s", t_no_tail):
        return []
    out = []
    for raw in re.split(r"\s+[/|]\s+", t_no_tail):
        p = clean_part(raw)
        if p and p not in out:
            out.append(p)
    return out


def groups(titles):
    """Unește titlurile care au măcar o parte curățată în comun (ex. 'MINOTAURE / MINOTAUR' cu 'Minotaur')."""
    parent = {t: t for t in titles}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    seen = {}
    for t in titles:
        keys = {norm(p) for p in parts(t)} | {norm(clean_part(t))} | {norm(t)}
        for a in keys:
            if not a:
                continue
            if a in seen:
                parent[find(t)] = find(seen[a])
            else:
                seen[a] = t
    out = {}
    for t in titles:
        out.setdefault(find(t), []).append(t)
    return list(out.values())


def latin_name(name, pid):
    if not name or LATIN.match(name) or not pid:
        return name
    try:
        for n in api(f"/person/{pid}").get("also_known_as") or []:
            if LATIN.match(n):
                return n
    except Exception:
        pass
    return name


def is_latin_script(s):
    """Returnează True dacă toate literele din șir aparțin alfabetului latin."""
    if not s:
        return True
    letters = [ch for ch in s if ch.isalpha()]
    return all(unicodedata.name(ch, "").startswith("LATIN ") for ch in letters)


def pick_poster(d):
    """Prioritizează posterul în română ('ro'), apoi engleză ('en'), apoi fără text (None)."""
    posters = (d.get("images") or {}).get("posters") or []
    lang_rank = {"ro": 0, "en": 1, None: 2, "": 2}
    valid = [p for p in posters if p.get("file_path") and p.get("iso_639_1") in lang_rank]
    if valid:
        valid.sort(
            key=lambda p: (
                lang_rank[p.get("iso_639_1")],
                -(p.get("vote_count") or 0),
                -(p.get("vote_average") or 0.0),
            )
        )
        return IMG + valid[0]["file_path"]
    return IMG + d["poster_path"] if d.get("poster_path") else None


def resolve_display_titles(movie, cnc_info, cinema_parts):
    """Întoarce (titlu_ro, subtitlu_mic):
    - Titlul principal este în limba română (TMDB RO -> CNC RO -> titlu cinema -> fallback TMDB).
    - Subtitlul mic este titlul original dacă folosește alfabet latin, altfel titlul în engleză;
      este None dacă coincide cu titlul principal.
    """
    orig = (movie.get("original_title") or "").strip()
    en = (movie.get("en_title") or "").strip()
    ro_tmdb = (movie.get("ro_title") or "").strip()
    orig_lang = (movie.get("orig_lang") or "").lower()

    # 1. Titlul principal în română
    if orig_lang == "ro":
        main_title = ro_tmdb or orig or movie.get("title")
    elif ro_tmdb:
        main_title = ro_tmdb
    elif cnc_info and cnc_info.get("ro"):
        main_title = cnc_info["ro"][0]
    else:
        local_ro = next(
            (p for p in cinema_parts if norm(p) not in {norm(orig), norm(en)} and is_latin_script(p)),
            None,
        )
        main_title = local_ro or movie.get("title") or en or orig

    # 2. Titlul mic dedesubt: original (dacă e latin) sau engleză (dacă e non-latin)
    if orig and is_latin_script(orig):
        sub_title = orig
    else:
        latin_cnc = next((x for x in (cnc_info.get("orig") if cnc_info else []) if is_latin_script(x)), None)
        latin_alt = next((x for x in (movie.get("alt_titles") or []) if is_latin_script(x)), None)
        sub_title = en or latin_cnc or latin_alt or None

    if not sub_title or norm(sub_title) == norm(main_title):
        sub_title = None

    return main_title, sub_title


def details(mid, prev=None):
    d = api(
        f"/movie/{mid}",
        language="ro-RO",
        append_to_response="credits,external_ids,alternative_titles,translations,images",
        include_image_language="ro,en,null",
    )
    cr = d.get("credits") or {}
    crew = cr.get("crew") or []

    alt_titles = []
    ro_alt_title = None
    for t in (d.get("alternative_titles") or {}).get("titles") or []:
        iso = (t.get("iso_3166_1") or "").upper()
        val = (t.get("title") or "").strip()
        if val and iso in {"RO", "US", "GB", "FR", "DE", "IT", "ES", "MD", ""} and val not in alt_titles:
            alt_titles.append(val)
        if val and iso == "RO" and not ro_alt_title:
            ro_alt_title = val

    ro_title, en_title, en_overview = None, None, ""
    ro_overview = (d.get("overview") or "").strip()
    for tr in (d.get("translations") or {}).get("translations") or []:
        lang = (tr.get("iso_639_1") or "").lower()
        td = tr.get("data") or {}
        if lang == "en":
            if td.get("title") and not en_title:
                en_title = td["title"].strip()
            if td.get("overview") and not en_overview:
                en_overview = td["overview"].strip()
        elif lang == "ro":
            if td.get("title"):
                t_ro = td["title"].strip()
                if not ro_title:
                    ro_title = t_ro
                if t_ro not in alt_titles:
                    alt_titles.append(t_ro)
            if td.get("overview") and not ro_overview:
                ro_overview = td["overview"].strip()

    if not ro_title and ro_alt_title:
        ro_title = ro_alt_title

    if en_title and en_title not in alt_titles:
        alt_titles.append(en_title)

    out = {
        "title": d.get("title") or en_title or d.get("original_title"),
        "ro_title": ro_title,
        "original_title": d.get("original_title"),
        "en_title": en_title,
        "alt_titles": alt_titles[:20],
        "orig_lang": d.get("original_language"),
        "year": (d.get("release_date") or "")[:4] or None,
        "poster": pick_poster(d),
        "directors": [latin_name(c["name"], c.get("id")) for c in crew if c.get("job") == "Director"][:3],
        "cast": [latin_name(c["name"], c.get("id")) for c in (cr.get("cast") or [])[:6]],
        "v": 4,
        "overview": ro_overview[:600],
        "overview_en": en_overview[:600],
        "imdb_id": (d.get("external_ids") or {}).get("imdb_id") or None,
        "runtime": d.get("runtime") or None,
        "fetched": now(),
    }
    # Păstrează nota Letterboxd deja salvată în cache la reîmprospătarea detaliilor
    if isinstance(prev, dict):
        if "lb" in prev:
            out["lb"] = prev["lb"]
        if "lb_ts" in prev:
            out["lb_ts"] = prev["lb_ts"]
    return out


def toks(text):
    return {w for w in norm(text).split() if len(w) >= 5 and w not in STOP}


def search(q, year, cache):
    qn = norm(q)
    if not qn:
        return []
    key = f"{qn}|{year or ''}"
    c = cache.setdefault("search", {}).get(key)
    if c and age_days(c.get("ts", "")) <= 3:
        return c["res"]
    params = {"query": q, "language": "ro-RO", "include_adult": "false"}
    if year:
        params["primary_release_year"] = year
    res = api("/search/movie", **params).get("results", [])
    res = [{k: r.get(k) for k in ("id", "title", "original_title", "release_date", "popularity")} for r in res[:10]]
    cache["search"][key] = {"res": res, "ts": now()}
    time.sleep(0.12)
    return res


def page_text(items, cache):
    """Citește pagina Eventbook din prima proiecție care are link eventbook.ro/film/..."""
    slug = None
    for s in items:
        u = s.get("url") or ""
        if "eventbook.ro" not in u:
            continue
        m = re.search(r"/film/([a-z0-9-]+)", u)
        if m:
            slug = m.group(1)
            break
    if not slug:
        return ""
    c = cache.setdefault("pages", {}).get(slug)
    if c and age_days(c.get("ts", "")) <= 14:
        return c["text"]
    try:
        req = urllib.request.Request(f"https://eventbook.ro/film/{slug}", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode("utf-8", "replace")
        cleaned = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
        cleaned = htmllib.unescape(re.sub(r"<[^>]+>", " ", cleaned))
        txt = re.sub(r"\s+", " ", cleaned)[:10000]
        cache["pages"][slug] = {"text": txt, "ts": now()}
        time.sleep(0.8)
        return txt
    except Exception:
        return ""


def name_in_text(name, ev_norm, ev_tokens):
    """Potrivește numele complet chiar și când ordinea cuvintelor e inversată (ex. Park Chan-wook vs Chan-wook Park)."""
    nn = norm(name)
    if not nn:
        return False
    if f" {nn} " in ev_norm:
        return True
    parts_n = [p for p in nn.split() if len(p) >= 2]
    if len(parts_n) >= 2 and all(p in ev_tokens for p in parts_n):
        return True
    return False


def title_match_score(movie, cinema_qns, cnc_orig_qns, cnc_ro_qns):
    """Compară titlurile (din cinema + CNC) cu toate variantele din TMDB (RO, EN, original, alternative)."""
    m_titles = [
        norm(x) for x in (
            [movie.get("title"), movie.get("original_title"), movie.get("en_title")]
            + (movie.get("alt_titles") or [])
        ) if norm(x)
    ]
    if not m_titles:
        return 0.0, None

    if any(q in m_titles for q in cnc_orig_qns):
        return 4.5, "titlu original CNC exact"
    if any(q in m_titles for q in cinema_qns + cnc_ro_qns):
        return 3.5, "titlu exact"
    all_qns = cnc_orig_qns + cinema_qns + cnc_ro_qns
    if any(len(q) >= 28 and any(mt.startswith(q) or q.startswith(mt) for mt in m_titles if len(mt) >= 20) for q in all_qns):
        return 3.0, "titlu prefix"
    best_r = max((SequenceMatcher(None, q, mt).ratio() for q in all_qns for mt in m_titles), default=0.0)
    if best_r >= 0.90:
        return 2.5, f"titlu ~{int(best_r * 100)}%"
    if best_r >= 0.80:
        return 1.2, f"titlu ~{int(best_r * 100)}%"
    return -1.5, "titlu diferit"


def score(movie, cinema_qns, cnc_orig_qns, cnc_ro_qns, ev_norm, ev_tokens, et,
          hy, hr, explicit_years, cert_year, newish, allow_old):
    sc, why = title_match_score(movie, cinema_qns, cnc_orig_qns, cnc_ro_qns)
    reasons = [why] if why else []

    # 1. Regizor (din Cine-max + descriere/pagină Eventbook)
    dir_hit = any(name_in_text(n, ev_norm, ev_tokens) for n in movie.get("directors") or [])
    if dir_hit:
        sc += 5.0
        reasons.append("regia coincide")

    # 2. Distribuție
    cast_hits = [n for n in movie.get("cast") or [] if name_in_text(n, ev_norm, ev_tokens)]
    if cast_hits:
        sc += min(2.5, 1.0 * len(cast_hits))
        reasons.append(f"actori ({len(cast_hits)})")

    # 3. Sinopsis (RO + fallback EN)
    ot = toks(movie.get("overview") or "") | toks(movie.get("overview_en") or "")
    if ot and et:
        common = ot & et
        if common:
            sc += min(4.0, 4.0 * len(common) / min(len(ot), len(et)))
            reasons.append(f"sinopsis ({len(common)} cuv.)")
        elif len(et) >= 10 and not dir_hit and not cast_hits:
            sc -= 1.0
            reasons.append("sinopsis fără legătură")

    # 4. An (tolerant la decalajul festival -> lansare RO de 1-2 ani)
    yr = int(movie["year"]) if str(movie.get("year") or "").isdigit() else 0
    year_conflict = False
    if yr and explicit_years:
        diff = min(abs(yr - y) for y in explicit_years)
        if diff == 0:
            sc += 4.0
            reasons.append("an din titlu exact")
        elif diff == 1:
            sc += 1.5
            reasons.append("an din titlu ±1")
        else:
            sc -= 5.0
            year_conflict = True
            reasons.append("an din titlu diferit")
    elif yr and hy:
        diffs = [h - yr for h in hy]  # pozitiv = TMDB mai vechi decât cinema (normal la filme de festival)
        min_abs = min(abs(d) for d in diffs)
        if min_abs == 0:
            sc += 3.0
            reasons.append("anul coincide")
        elif min_abs == 1:
            sc += 2.0
            reasons.append("anul ±1")
        elif any(d == 2 for d in diffs):
            sc += 0.5
            reasons.append("decalaj festival 2 ani")
        elif min_abs >= 4 or any(d <= -2 for d in diffs):
            sc -= 3.5
            year_conflict = True
            reasons.append("anul nu coincide")
        else:
            sc -= 1.5
            reasons.append("anul diferă")
    elif yr and cert_year:
        if yr > cert_year + 1:
            sc -= 3.5
            year_conflict = True
            reasons.append("mai nou decât certificatul CNC")
        elif cert_year - 2 <= yr <= cert_year:
            sc += 1.0
            reasons.append("compatibil cu data CNC")

    # 5. Durată (recompensă + penalizare dură la scurtmetraj vs lungmetraj)
    rt = movie.get("runtime")
    if rt and hr:
        min_rdiff = min(abs(rt - h) for h in hr)
        if min_rdiff <= 3:
            sc += 2.5
            reasons.append("durata coincide")
        elif min_rdiff <= 7:
            sc += 1.0
            reasons.append("durata apropiată")
        elif min_rdiff >= 20:
            sc -= 3.5
            reasons.append(f"durată diferită ({rt} vs {hr[0]} min)")

    # 6. Recență (doar când nu e Cinematecă / re-release / an vechi)
    if yr and not allow_old and not explicit_years:
        if yr >= YEAR - 1:
            sc += 1.2
        elif yr == YEAR - 2:
            sc += 0.5
        if newish and yr < YEAR - 2:
            sc -=
