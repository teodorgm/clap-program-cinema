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
import sali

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
    r"\b(?:proiec[tț]ie\s+special[ăa]|avanpremier[ăa]|premier[ăa]|preview|re-?release|relansar[ea]|"
    r"vers(?:iunea)?\.?\s*restaurat[ăa]|restaurat\s*4k|4k\s*restoration|dublat|subtitrat|"
    r"4dx|imax|3d|vip|infinity\s*vision|dolby\s*atmos)\b|\((?:\d{4}|ro|en|fr|sub|dub|4k|3d)\)|\[(?:\d{4}|4k|3d|sub|dub)\]",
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
        for m in re.findall(r"[\(\[]\s*((?:19|20)\d{2})\s*[\)\]]", t or ""):
            y = int(m)
            if 1900 <= y <= YEAR + 1 and y not in ys:
                ys.append(y)
    return ys


def clean_part(p):
    p = htmllib.unescape(p or "").strip()
    if len(p) >= 38:  # titlu trunchiat la 40 de caractere (Cinema City): scoate "d"/"dub" rămas
        p = re.sub(r"\s+d(?:u(?:b(?:l(?:a(?:t)?)?)?)?)?$", "", p, flags=re.I)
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
        ks = sorted({(norm(clean_part(t)), t) for t in titles})
        for a, ta in ks:
            if len(a) >= 30:
                for b, tb in ks:
                    if tb != ta and len(b) > len(a) and b.startswith(a):
                        parent[find(ta)] = find(tb)
    out = {}
    for t in titles:
        out.setdefault(find(t), []).append(t)
    return list(out.values())


def latin_name(name, pid, all_names=None):
    """Întoarce numele în alfabet latin pentru o persoană.
    all_names = lista de alternative deja cunoscute din credits sau details.
    """
    if not name:
        return name
    if LATIN.match(name):
        return name
    # Încearcă mai întâi din lista de alternative deja încărcate (evită API call extra)
    if all_names:
        for n in all_names:
            if n and LATIN.match(n):
                return n
    # Dacă nu găsim, interogăm API-ul pentru persoană
    if not pid:
        return name
    try:
        person_data = api(f"/person/{pid}")
        # Verifică numele principal englezesc
        eng_name = person_data.get("name", "")
        if eng_name and LATIN.match(eng_name):
            return eng_name
        # Verifică also_known_as
        for n in person_data.get("also_known_as") or []:
            if n and LATIN.match(n):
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

AGE_TAG = re.compile(r"\s+(\d{1,2})\s*\+{1,2}\s*$")
KIDS_BLOCK_GENRES = {27, 53, 80, 99, 10752}  # horror, thriller, crime, documentar, război


def norm_age(a):
    """'15+' -> 'N-15', '12+' -> 'AP-12', '18+' -> 'IM-18', 'N15' -> 'N-15'."""
    if not a:
        return a
    u = re.sub(r"[.\s]", "", str(a)).upper()
    m = re.fullmatch(r"(\d{1,2})\+?", u)
    if m:
        n = int(m.group(1))
        return "IM-18" if n >= 18 else "N-15" if n >= 15 else "AP-12" if n >= 12 else "AG"
    m = re.fullmatch(r"(AP|N|IM)-?(\d{1,2})", u)
    return f"{m.group(1)}-{m.group(2)}" if m else str(a).strip()


def fix_titles(parts_list):
    """Repară titlurile trunchiate la 40 de caractere (Cinema City) cu varianta completă de la alt cinema
    și pune spațiul lipsă după ':' (ex. 'Rocky:Povestea' -> 'Rocky: Povestea')."""
    fixed = [re.sub(r":(?=[^\s\d])", ": ", p) for p in parts_list]
    out = []
    for p in fixed:
        n = norm(p)
        longer = next((q for q in fixed if len(q) > len(p) and len(n) >= 30 and norm(q).startswith(n)), None)
        pick = longer or p
        if pick not in out:
            out.append(pick)
    return out


def _cert(d, country):
    for r in (d.get("release_dates") or {}).get("results") or []:
        if r.get("iso_3166_1") == country:
            for x in r.get("release_dates") or []:
                if x.get("certification"):
                    return x["certification"]
    return ""


def is_kids(movie, age, items):
    """Prudent: ascunde doar când e destul de sigur că e film pentru copii."""
    g = set(movie.get("genres") or [])
    if not (g & {16, 10751}):
        return False
    if g & KIDS_BLOCK_GENRES:
        return False
    us = movie.get("cert_us") or ""
    if us in {"PG-13", "R", "NC-17"} or age in {"N-15", "IM-18", "IM-18-XXX"}:
        return False
    if us == "G" or age == "AG":
        return True
    n = len(items)
    dub_share = (sum(1 for s in items if s.get("dubbed")) / n) if n else 0
    return 16 in g and 10751 in g and dub_share >= 0.6
def details(mid, prev=None):
    d = api(
        f"/movie/{mid}",
        language="ro-RO",
        append_to_response="credits,external_ids,alternative_titles,translations,images,release_dates",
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
        "directors": [latin_name(c["name"], c.get("id"), [c.get("name")]) for c in crew if c.get("job") == "Director"][:3],
        "cast": [latin_name(c["name"], c.get("id"), [c.get("name")]) for c in (cr.get("cast") or [])[:6]],
        "v": 5,
        "genres": [g.get("id") for g in (d.get("genres") or []) if g.get("id")],
        "cert_us": _cert(d, "US"),
        "cert_ro": _cert(d, "RO"),
        "vote_average": d.get("vote_average"),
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
    roman = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"}
    nums = lambda s: [t for t in s.split() if t.isdigit() or t in roman]
    best_r = max((SequenceMatcher(None, q, mt).ratio() for q in all_qns for mt in m_titles if nums(q) == nums(mt)), default=0.0)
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
            sc -= 8.0  # Penalizare mult mai mare pentru an complet diferit când e explicit în titlu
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
            sc -= 6.0  # Penalizare mai mare pentru diferențe mari de an
            year_conflict = True
            reasons.append("anul nu coincide")
        else:
            sc -= 2.0  # Penalizare mai mare și pentru diferențe moderate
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
            sc -= 3.5
            reasons.append("film nou, candidat vechi")

    return round(sc, 1), reasons, year_conflict, dir_hit


def resolve(grp, items, cache, cnc_reg):
    cinema_parts = []
    for t in grp:
        for p in parts(t):
            if p not in cinema_parts:
                cinema_parts.append(p)
    if not cinema_parts:
        return None, None, "program de scurtmetraje, nu caut", None

    explicit_years = extract_years_from_titles(grp)
    hy = sorted({int(s["year"]) for s in items if str(s.get("year") or "").isdigit()} | set(explicit_years))
    hr = sorted({int(s["runtime"]) for s in items if str(s.get("runtime") or "").isdigit()})

    # Cross-check CNC (titlu original, aka, an/durată din arta.html, anul certificatului)
    cnc_info = cnc_reg.enrich(cinema_parts + list(grp), years=hy, runtimes=hr) if cnc_reg else None
    if cnc_info:
        if cnc_info.get("year") and cnc_info["year"] not in hy:
            hy.append(cnc_info["year"])
        if cnc_info.get("runtime") and cnc_info["runtime"] not in hr:
            hr.append(cnc_info["runtime"])

    cnc_orig = cnc_info["orig"] if cnc_info else []
    cnc_ro = cnc_info["ro"] if cnc_info else []
    cert_year = cnc_info["cert_year"] if cnc_info else None

    cinema_qns = [norm(p) for p in cinema_parts if norm(p)]
    cnc_orig_qns = [norm(p) for p in cnc_orig if norm(p)]
    cnc_ro_qns = [norm(p) for p in cnc_ro if norm(p)]

    newish = any(re.search(r"avanpremier|premier|preview", norm(s.get("note") or "")) for s in items)
    allow_old = (
        bool(explicit_years and min(explicit_years) < YEAR - 2)
        or any(s.get("cinema") in {"eforie", "union"} for s in items)
        or any("re release" in norm(s.get("note") or "") for s in items)
    )

    search_years = [None]
    for y in hy[:2]:
        for cand_y in (y, y - 1):
            if cand_y not in search_years:
                search_years.append(cand_y)
    if len(search_years) == 1 and (newish or cert_year in {YEAR, YEAR - 1}):
        search_years.extend([YEAR, YEAR - 1])

    # Ordine interogări: 1) titlu original CNC, 2) titluri cinema, 3) titlu RO CNC
    ordered_queries = []
    seen_q = set()
    for q in cnc_orig + cinema_parts + cnc_ro:
        cq = clean_part(q)
        nq = norm(cq)
        if cq and nq and nq not in seen_q:
            seen_q.add(nq)
            ordered_queries.append(cq)

    cands = {}

    def collect(qlist, base_prio=0):
        for q_idx, q in enumerate(qlist):
            for y_idx, yr in enumerate(search_years):
                if y_idx > 1 and cands:
                    continue
                for rank_idx, r in enumerate(search(q, yr, cache)):
                    mid = r["id"]
                    r_names = [norm(r.get("title")), norm(r.get("original_title"))]
                    exact_hit = norm(q) in r_names
                    if not exact_hit and rank_idx >= 4:
                        continue
                    rd = (r.get("release_date") or "")[:4]
                    ry = int(rd) if rd.isdigit() else 0
                    year_close = bool(ry and hy and min(abs(ry - h) for h in hy) <= 2)
                    prio = (
                        1 if exact_hit else 0,
                        1 if year_close else 0,
                        -base_prio,
                        -q_idx,
                        -rank_idx,
                        r.get("popularity") or 0,
                    )
                    if mid not in cands or prio > cands[mid][0]:
                        cands[mid] = (prio, r)

    collect(ordered_queries, base_prio=0)

    # Fallback după ':' sau ' - ' (pentru titluri cu subtitlu adăugat local)
    need_strong_ev = False
    if not cands and not NON_MOVIE_EVENT.search(norm(" ".join(grp))):
        fb = []
        for t0 in cinema_parts + cnc_orig:
            for seg in re.split(r":\s+|\s+[-–—]\s+", t0):
                seg = clean_part(seg)
                ns = norm(seg)
                if len(seg) >= 4 and ns and ns not in seen_q:
                    seen_q.add(ns)
                    fb.append(seg)
        if fb:
            collect(fb, base_prio=1)
            need_strong_ev = bool(cands)

    if not cands:
        return None, None, "niciun candidat TMDB", cnc_info

    # Dovezi din toate sursele (inclusiv regizori din Cine-max + pagina Eventbook)
    dir_texts = [" ".join(s.get("directors") or []) for s in items]
    ev = " ".join(
        list(grp)
        + [s.get("note") or "" for s in items]
        + [s.get("desc") or "" for s in items]
        + dir_texts
        + [page_text(items, cache)]
    )
    ev_norm = f" {norm(ev)} "
    ev_tokens = set(ev_norm.split())
    et = toks(ev)

    movies_cache = cache.setdefault("movies", {})
    ranked = []
    top_mids = sorted(cands.items(), key=lambda kv: kv[1][0], reverse=True)[:8]
    for mid, _ in top_mids:
        m = movies_cache.get(str(mid))
        if not m or m.get("v", 0) < 5 or age_days(m.get("fetched", "")) > 14:
            m = movies_cache[str(mid)] = details(mid, prev=m)
            time.sleep(0.12)
        sc, reasons, year_conflict, dir_hit = score(
            m, cinema_qns, cnc_orig_qns, cnc_ro_qns, ev_norm, ev_tokens, et,
            hy, hr, explicit_years, cert_year, newish, allow_old,
        )
        ranked.append((sc, mid, m, reasons, year_conflict, dir_hit))

    ranked.sort(key=lambda x: x[0], reverse=True)
    best_sc, best_mid, best_m, best_why, year_conflict, dir_hit = ranked[0]
    second = ranked[1] if len(ranked) > 1 else None

    cnc_tag = f" [CNC:{cnc_info['orig'][0]!r}]" if cnc_info and cnc_info.get("orig") else ""
    info = f"scor {best_sc}{cnc_tag}: {', '.join(best_why) or 'doar căutare'}"
    if second:
        info += f" | al doilea: #{second[1]} {second[2]['title']!r} ({second[2]['year']}) scor {second[0]}"

    if year_conflict and not dir_hit:
        return None, None, f"RESPINS (anul nu coincide) #{best_mid} {best_m['title']!r} ({best_m['year']}); {info}", cnc_info
    mts = [norm(x) for x in [best_m.get("title"), best_m.get("original_title"), best_m.get("en_title")] + (best_m.get("alt_titles") or []) if norm(x)]
    prefix_hit = any(len(mt) >= 6 and q.startswith(mt + " ") for q in cinema_qns for mt in mts)
    sin_n = max([int(m.group(1)) for r in best_why for m in [re.match(r"sinopsis \((\d+) cuv", r)] if m] or [0])
    if "titlu diferit" in best_why and not dir_hit and not prefix_hit and sin_n < 3 and not any(r.startswith("actori") for r in best_why):
        return None, None, f"RESPINS (titlu diferit, dovezi insuficiente) #{best_mid} {best_m['title']!r} ({best_m['year']}); {info}", cnc_info
    if need_strong_ev and best_sc < 5.0:
        return None, None, f"RESPINS (căutat după ':', dovezi insuficiente) #{best_mid}; {info}", cnc_info
    if best_sc < 3.5:
        return None, None, f"RESPINS #{best_mid} {best_m['title']!r} ({best_m['year']}); {info}", cnc_info
    if second and (best_sc - second[0]) < 1.0 and best_sc < 6.0:
        return None, None, f"AMBIGUU #{best_mid} vs #{second[1]}; {info}", cnc_info

    kind = "cnc+tmdb" if (cnc_info and any("CNC" in r for r in best_why)) else "tmdb"
    return best_mid, kind, info, cnc_info


def imdb_ratings(ids):
    """Notele IMDb din datasets oficiale (fără cheie). Doar uz necomercial."""
    out = {}
    req = urllib.request.Request("https://datasets.imdbws.com/title.ratings.tsv.gz", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=180) as r, gzip.GzipFile(fileobj=r) as g:
        for line in io.TextIOWrapper(g, encoding="utf-8"):
            tid, _, rest = line.partition("\t")
            if tid in ids:
                rating, _, votes = rest.rstrip("\n").partition("\t")
                out[tid] = (float(rating), int(votes))
    return out


def letterboxd(tmdb_id):
    """Citește nota din pagina publică Letterboxd (nu există API liber). Nota e pe scara 0-5."""
    req = urllib.request.Request(f"https://letterboxd.com/tmdb/{tmdb_id}/", headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=30) as r:
        page = r.read().decode("utf-8", "replace")
    m = re.search(r'"aggregateRating"\s*:\s*\{[^}]*?"ratingValue"\s*:\s*"?([0-9.]+)', page)
    return round(float(m.group(1)), 2) if m else None


def main():
    data = load(DATA, None)
    if not data:
        raise SystemExit("Lipsește docs/data/screenings.json — rulează întâi scrape.py")
    cache = load(CACHE, {"search": {}, "pages": {}, "movies": {}})
    cache.setdefault("search", {})
    cache.setdefault("pages", {})
    cache.setdefault("movies", {})

    try:
        over = {norm(k): v for k, v in json.loads(OVERRIDES.read_text("utf-8")).items()}
        print(f"Overrides: {len(over)} intrări citite din {OVERRIDES.resolve()}")
    except FileNotFoundError:
        over = {}
        print(f"ATENȚIE: nu găsesc {OVERRIDES.resolve()} (overrides ignorate)")
    except Exception as e:
        over = {}
        print("ATENȚIE: overrides.json are o eroare și e ignorat complet:", repr(e))
    nonfilm_codes = {"n", "nf", "nu", "nonfilm"}

    cnc_reg = None
    try:
        cnc_reg = cnc.load()
    except Exception as e:
        print("ATENTIE: nu am putut încărca registrul CNC:", repr(e))

    use_tmdb = bool(TOKEN)
    if not TOKEN:
        print("ATENTIE: TMDB_TOKEN lipsește; filmele rămân cu datele din scrapere.")
    else:
        try:
            api("/configuration")
            print("TMDB: autentificare reușită.")
        except urllib.error.HTTPError as e:
            use_tmdb = False
            print(f"ATENTIE: TMDB a respins tokenul (HTTP {e.code}). Verifică secretul TMDB_TOKEN: trebuie 'API Read Access Token' "
                  "(lung, începe cu eyJ) sau 'API Key' (32 de caractere), cel curent, fără ghilimele. Continuu fără TMDB.")
        except Exception as e:
            use_tmdb = False
            print("ATENTIE: nu pot contacta TMDB:", repr(e))

    for s in data["screenings"]:
        m_age = AGE_TAG.search(s.get("title") or "")
        if m_age:
            s["age"] = s.get("age") or norm_age(m_age.group(1) + "+")
            s["title"] = AGE_TAG.sub("", s["title"]).strip()
    if re.search(r"infinity\s*vision", s.get("title") or "", re.I):
        s["title"] = re.sub(r"\s*[-–—:|]?\s*infinity\s*vision\b", "", s["title"], flags=re.I).strip(" -–—:|")
        tech = list(s.get("tech") or [])
        if "Infinity Vision" not in tech:
            tech.append("Infinity Vision")
        s["tech"] = tech

    titles = sorted({s["title"] for s in data["screenings"]})
    by_title = {}
    for s in data["screenings"]:
        by_title.setdefault(s["title"], []).append(s)

    errors = 0
    films = {}
    film_ctx = {}
    kids_forced = {}
    work = []
    for g in groups(titles):
        its = [s for t in g for s in by_title[t]]
        years = {str(s.get("year")) for s in its if s.get("year")}
        if len(years) >= 2:  # același titlu, filme diferite (ani diferiți în Cinema City)
            for y in sorted(years | {""}):
                part = [s for s in its if str(s.get("year") or "") == y]
                if part:
                    work.append((g, part, y))
        else:
            work.append((g, its, ""))

    for grp, items, tag in work:
        mid, kind, why, cnc_info = None, None, "", None
        is_nonfilm, kids_ov = False, None
        for t in grp:
            nt = norm(t)
            if nt in over:
                v = over[nt]
                if isinstance(v, str) and v.strip().lower() in nonfilm_codes:
                    kind, is_nonfilm, why = "manual", True, "marcat ca „nu e film”"
                    break
                if isinstance(v, dict):
                    kids_ov = v.get("kids")
                    if "id" not in v:  # doar marcaj pentru copii; potrivirea rămâne automată
                        break
                    v = v.get("id")
                kind, mid, why = "manual", (v or None), "override manual"
                break
        if use_tmdb and mid is None and kind != "manual":
            try:
                mid, kind, why, cnc_info = resolve(grp, items, cache, cnc_reg)
            except Exception as e:
                errors += 1
                why = "EROARE TMDB " + repr(e)
        elif not use_tmdb and cnc_reg:
            hy = [int(s["year"]) for s in items if str(s.get("year") or "").isdigit()]
            hr = [int(s["runtime"]) for s in items if str(s.get("runtime") or "").isdigit()]
            cnc_info = cnc_reg.enrich(list(grp), years=hy, runtimes=hr)

        movie = None
        if mid:
            prev_m = cache["movies"].get(str(mid))
            if use_tmdb and (not prev_m or prev_m.get("v", 0) < 5 or age_days(prev_m.get("fetched", "")) > 14):
                try:
                    movie = cache["movies"][str(mid)] = details(mid, prev=prev_m)
                    time.sleep(0.12)
                except Exception as e:
                    errors += 1
                    print("  EROARE TMDB la detalii:", mid, repr(e))
                    movie = prev_m
            else:
                movie = prev_m

        # Vârsta: CNC are prioritate (potrivire exactă), altfel eticheta cinematografului, uniformizată
        cnc_age = norm_age(cnc_info["age"]) if cnc_info and cnc_info.get("age") else None
        for s in items:
            own = norm_age(s.get("age"))
            if cnc_age and (cnc_info.get("kind") == "exact" or not own):
                s["age"] = cnc_age
            elif own:
                s["age"] = own

        # Evenimente (dezbateri, programe cu '+'): titlul evenimentului rămâne ca notă sub titlul filmului
        if movie:
            movie_norms = {norm(x) for x in [movie.get("title"), movie.get("original_title"), movie.get("en_title"),
                                             movie.get("ro_title")] + (movie.get("alt_titles") or [])
                           + ((cnc_info.get("ro", []) + cnc_info.get("orig", [])) if cnc_info else []) if norm(x)}
            for s in items:
                t0 = s.get("title") or ""
                n0 = norm(t0)
                same_title = any(n0 == mt or n0.startswith(mt + " ") or mt.startswith(n0 + " ") for mt in movie_norms)
                if (not parts(t0)) or (NON_MOVIE_EVENT.search(n0) and not same_title):
                    note0 = (s.get("note") or "").strip()
                    s["note"] = t0 if not note0 else (t0 if norm(note0) in norm(t0) else f"{t0} · {note0}")

        poster_eb = next((s["poster"] for s in items if s.get("poster")), None)
        dirs_scr = next((s["directors"] for s in items if s.get("directors")), [])
        rt_scr = next((s["runtime"] for s in items if s.get("runtime")), None)
        yr_scr = next((str(s["year"]) for s in items if s.get("year")), None)
        label = " | ".join(grp)
        cinema_parts = fix_titles([p for t in grp for p in parts(t)])

        if movie:
            key = f"tmdb:{mid}"
            display_title, display_sub = resolve_display_titles(movie, cnc_info, cinema_parts)
            films.setdefault(key, {
                "tmdb_id": mid,
                "title": display_title,
                "original_title": display_sub,
                "raw_original_title": movie["original_title"],
                "en_title": movie.get("en_title"),
                "year": movie["year"],
                "orig_lang": movie.get("orig_lang"),
                "poster": movie["poster"] or poster_eb,
                "directors": movie["directors"] or dirs_scr,
                "imdb_id": movie["imdb_id"],
                "runtime": movie["runtime"] or rt_scr,
                "source": "tmdb",
            })
            print(f"  {kind:12} {label!r} -> #{mid} {display_title!r} (sub: {display_sub!r}) ({movie['year']}) [{why}]")
            ctx = film_ctx.setdefault(key, {"movie": movie, "cnc": None, "parts": [], "items": []})
            ctx["parts"] += cinema_parts
            ctx["items"] += items
            ctx["cnc"] = ctx["cnc"] or cnc_info
        else:
            key = "t:" + norm(sorted(grp, key=lambda t: ("/" in t, len(t)))[0]) + (f"|{tag}" if tag else "")
            single = [t for t in grp if not parts(t) or len(parts(t)) == 1]
            if single:
                title = single[0]
                other = [p for t in grp for p in parts(t) if norm(p) != norm(title)]
            else:
                p = parts(grp[0])
                title, other = (p[-1], p[:-1]) if p else (grp[0], [])
            if cnc_info and cnc_info.get("ro"):
                title = cnc_info["ro"][0]
            orig_fb = (cnc_info["orig"][0] if cnc_info and cnc_info.get("orig") else (other[0] if other else None))
            if orig_fb and (not is_latin_script(orig_fb) or norm(orig_fb) == norm(title)):
                orig_fb = next((x for x in other if is_latin_script(x) and norm(x) != norm(title)), None)
            year_fb = (str(cnc_info["year"]) if cnc_info and cnc_info.get("year") else yr_scr)
            rt_fb = (cnc_info["runtime"] if cnc_info and cnc_info.get("runtime") else rt_scr)
            films.setdefault(key, {
                "tmdb_id": None,
                "title": title,
                "original_title": orig_fb,
                "year": year_fb,
                "orig_lang": None,
                "poster": poster_eb,
                "directors": dirs_scr,
                "imdb_id": None,
                "runtime": rt_fb,
                "source": "eventbook",
                "nonfilm": is_nonfilm,
            })
            if is_nonfilm:
                print(f"  NU E FILM    {label!r}")
            else:
                print(f"  NEPOTRIVIT {label!r} [{why}] cheie overrides.json: {norm(grp[0])!r}")
        if kids_ov is not None:
            kids_forced[key] = bool(kids_ov)
        for s in items:
            s["film"] = key

    for key, ctx in film_ctx.items():
        t_main, t_sub = resolve_display_titles(ctx["movie"], ctx["cnc"], fix_titles(ctx["parts"]))
        films[key]["title"], films[key]["original_title"] = t_main, t_sub
        ages = [s.get("age") for s in ctx["items"] if s.get("age")]
        age0 = ages[0] if ages else None
        films[key]["kids"] = is_kids(ctx["movie"], age0, ctx["items"])
        gset = set(ctx["movie"].get("genres") or [])
        if not films[key]["kids"] and (gset & {16, 10751}):
            n_dub = sum(1 for s in ctx["items"] if s.get("dubbed"))
            print(f"  COPII? nu: {t_main!r} | genuri {sorted(gset)} | US {ctx['movie'].get('cert_us') or '-'} | "
                  f"vârstă {age0 or '-'} | dublat {n_dub}/{len(ctx['items'])}")
    for key, val in kids_forced.items():
        if key in films:
            films[key]["kids"] = val

    # Note IMDb (datasets) și, opțional, Letterboxd
    ids = {f["imdb_id"] for f in films.values() if f.get("imdb_id")}
    if ids:
        try:
            r = imdb_ratings(ids)
            for f in films.values():
                if f.get("imdb_id") in r:
                    f["imdb_rating"], f["imdb_votes"] = r[f["imdb_id"]]
            print(f"IMDb: note găsite pentru {len(r)} din {len(ids)} filme.")
        except Exception as e:
            print("IMDb: nu am putut citi notele:", repr(e))

    if USE_LB:
        blocked = False
        for f in films.values():
            if not f.get("tmdb_id") or blocked:
                continue
            m = cache["movies"].setdefault(str(f["tmdb_id"]), {})
            if age_days(m.get("lb_ts", "")) > 7:
                try:
                    m["lb"], m["lb_ts"] = letterboxd(f["tmdb_id"]), now()
                    time.sleep(2)
                except urllib.error.HTTPError as e:
                    print("Letterboxd: răspuns", e.code, "- opresc citirea notelor.")
                    blocked = e.code in (403, 429)
                except Exception as e:
                    print("Letterboxd: eroare", repr(e))
            if m.get("lb"):
                f["lb_rating"] = m["lb"]
        print("Letterboxd: note găsite pentru", sum(1 for f in films.values() if f.get("lb_rating")), "filme.")

    for s in data["screenings"]:
        s.pop("desc", None)
    try:
        sali.annotate(data["screenings"], data["cinemas"])
    except Exception as e:
        print("Săli: eroare, trec peste:", repr(e))
    rng = {}
    for s in data["screenings"]:
        a = rng.setdefault(s["cinema"], [s["date"], s["date"], 0])
        a[0] = min(a[0], s["date"])
        a[1] = max(a[1], s["date"])
        a[2] += 1
    for k, (a, b, n) in sorted(rng.items()):
        print(f"  Intervalul de date {k}: {a} … {b} ({n} proiecții)")
    data["films"] = films
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), "utf-8")
    n_t = sum(1 for f in films.values() if f["source"] == "tmdb")
    n_x = sum(1 for f in films.values() if f.get("nonfilm"))
    print(f"\nFilme: {len(films)} (TMDB: {n_t}, doar Eventbook: {len(films) - n_t}, nu sunt filme: {n_x}) | erori TMDB: {errors}")


if __name__ == "__main__":
    main()
