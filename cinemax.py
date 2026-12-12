"""Cine-max București Veranda: citește programul din /main-ajax (POST) și îl aduce în formatul comun."""
import html as htmllib
import http.cookiejar
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, date, timedelta

BASE = "https://www.cine-max.ro"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
PAGE = BASE + "/filme/program?tx_cinemax_cine%5Bcity%5D=15&cHash=e51a555a3b2c4b1317fde162bf3761e4"
CINEMA_KEY = "cinemax"

# Prețuri după pagina lor de prețuri (lista "valabilă din 31.10.2025": de verificat periodic).
ADULT = {0: 17, 1: 19, 2: 19, 3: 31, 4: 31, 5: 37, 6: 37}      # luni=0 ... duminică=6
REDUCED = {0: 17, 1: 19, 2: 19, 3: 22, 4: 22, 5: 25, 6: 25}    # copii, studenți, pensionari
VIP_PRICE = 99
# Zile cu tarif de weekend (sărbători legale fixe; cele mobile, ca Paștele, NU sunt incluse)
HOLIDAYS = {"01-01", "01-02", "01-24", "05-01", "06-01", "08-15", "11-30", "12-01", "12-25", "12-26"}


def _clean(s):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def _prices(d, vip, ultrax=False):
    wd = 5 if d.strftime("%m-%d") in HOLIDAYS else d.weekday()
    if vip:
        return {"adult": VIP_PRICE}, {}
    extra = 4 if ultrax else 0
    adult, red = ADULT[wd] + extra, REDUCED[wd] + extra
    if REDUCED[wd] == ADULT[wd]:
        return {"adult": adult, "student": red, "pensioner": red, "child": red}, {}
    return {"adult": adult, "student": red}, {"pensioner": red, "child": red}


def parse_day(html, day_iso, seen=None):
    """Întoarce lista de proiecții dintr-un răspuns /main-ajax pentru o zi."""
    seen = seen if seen is not None else {"flags": set(), "typ": set(), "uids": set()}
    d = datetime.strptime(day_iso, "%Y-%m-%d").date()
    out = []
    for b in html.split("<!--List Item-->"):
        ul = re.search(r"<ul class='time-list'>(.*?)</ul>", b, re.S)
        if not ul:
            continue
        m = re.search(r"<span class='h1'><a href='/filme/film/([^']+)'[^>]*>(.*?)</a></span>", b, re.S)
        if not m:
            continue
        slug, title = m.group(1), _clean(m.group(2))
        typ = re.search(r"<span class='typ'>\s*([^<]*?)\s*<!--(.*?)-->", b, re.S)
        dim, ver = (_clean(typ.group(1)), typ.group(2).strip()) if typ else ("", "")
        seen["typ"].add(f"{dim}|{ver}")
        tech = ["3D"] if "3D" in dim.upper() else []
        extra = re.sub(r"(?i)\b[23]D\b", "", dim).strip().upper()
        note = None
        if "ATMOS" in extra:
            tech.append("Dolby Atmos")
        if "PREMIER" in extra:
            note = "Premieră"
        dubbed = "DUB" in ver.upper()
        subs = []
        sm = re.search(r"(?i)\b([A-Z]{2})\s*SUB\b", ver)
        if sm:
            subs = [sm.group(1).upper()]
        rt = re.search(r"(\d+)\s*min", b)
        dr = re.search(r"<label>Regizor:</label><span>(.*?)</span>", b, re.S)
        directors = [x.strip() for x in _clean(dr.group(1)).split(",") if x.strip()] if dr else []
        poster = re.search(r"<img[^>]*\bsrc=\"([^\"]+)\"", b)
        film_url = f"{BASE}/filme/film/{slug}"
        for li in re.finditer(r"<li class='([^']*)'>(.*?)</li>", ul.group(1), re.S):
            cls, body = li.group(1), li.group(2)
            tm = re.search(r'<span class="time">(\d{1,2}):(\d{2})</span>', body)
            if not tm:
                continue
            hh, mm = int(tm.group(1)), tm.group(2)
            link = re.search(r'<a href="(https://tickets\.cine-max\.ro/[^"]+)"', body)
            flags = re.findall(r"class='flag ([^']*)'", body)
            for f in flags:
                seen["flags"].add(f.strip())
            for u in re.findall(r"action-uid-(\d+)", cls):
                seen["uids"].add(u)
            vip = any("vip" in f.lower() for f in flags)
            ultrax = any("ultrax" in f.lower() for f in flags)
            t = list(tech) + (["VIP"] if vip else []) + (["UltraX"] if ultrax else [])
            prices, box = _prices(d, vip, ultrax)
            tid = re.search(r"/(\d+)$", link.group(1)) if link else None
            out.append({
                "id": f"{CINEMA_KEY}-{tid.group(1)}" if tid else f"{CINEMA_KEY}-{day_iso}-{hh:02d}{mm}-{slug}",
                "cinema": CINEMA_KEY, "date": day_iso, "time": f"{hh:02d}:{mm}",
                "title": title, "age": None, "note": note,
                "audio": ["RO"] if dubbed else [], "subs": subs, "dubbed": dubbed,
                "tech": t, "prices": prices, "box": box, "status": "ok",
                "url": link.group(1) if link else film_url, "book": link.group(1) if link else None,
                "hall": None, "poster": poster.group(1) if poster else None, "year": None,
                "runtime": int(rt.group(1)) if rt else None, "directors": directors,
            })
    return out


def _opener():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def _req(op, url, data=None, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "ro-RO,ro;q=0.9"}
    h.update(headers or {})
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    with op.open(urllib.request.Request(url, data=body, headers=h), timeout=40) as r:
        return r.read().decode("utf-8", "replace")


def scrape_cinemax():
    """Întoarce (proiecții, stats). stats = {"ok", "count", "error", "days"}."""
    stats = {"ok": False, "count": 0, "error": None, "days": 0}
    seen = {"flags": set(), "typ": set(), "uids": set()}
    items = {}
    try:
        op = _opener()
        page = _req(op, PAGE, headers={"Accept": "text/html,*/*;q=0.8"})
        pid = (re.search(r"value=['\"]([^'\"]*)['\"]\s+id=['\"]currentPID['\"]", page) or [None, "452"])[1]
        kino = (re.search(r"value=['\"]([^'\"]*)['\"]\s+id=['\"]kinoUid['\"]", page) or [None, "15"])[1]
        
        # În loc să luăm zilele din butoane, generăm manual următoarele 45 zile
        # pentru a prinde și biletele puse în avans pentru blockbuster-uri
        days = []
        start_date = date.today()
        for i in range(45):  # 45 zile în avans
            d = start_date + timedelta(days=i)
            days.append(d.strftime("%d.%m.%Y"))
        
        print(f"  Cine-max: interoghez {len(days)} zile (de la {days[0]} până la {days[-1]})")
        
        hdr = {"Accept": "*/*", "X-Requested-With": "XMLHttpRequest", "Referer": BASE + "/filme/program",
               "Origin": BASE, "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"}
        failed = []
        empty = 0  # zile fără proiecții
        for dd in days:
            iso = datetime.strptime(dd, "%d.%m.%Y").strftime("%Y-%m-%d")
            data = {
                "tx_cinemax_ajax[day]": dd, "tx_cinemax_ajax[pid]": pid, "tx_cinemax_ajax[missingTechnology]": "",
                "tx_cinemax_ajax[technologySelection]": "", "tx_cinemax_ajax[uid]": "",
                "tx_cinemax_ajax[viewType]": "filterResults", "tx_cinemax_ajax[listType]": "list",
                "tx_cinemax_ajax[nextDays]": "1", "tx_cinemax_ajax[kino]": kino,
                "tx_cinemax_ajax[specialFilter]": "", "tx_cinemax_ajax[jazykFilter]": "",
            }
            body = None
            for _ in range(2):
                try:
                    body = _req(op, BASE + "/main-ajax", data, hdr)
                    break
                except Exception:
                    time.sleep(2)
            if body is None:
                failed.append(dd)
                continue
            got = parse_day(body, iso, seen)
            if got:
                for s in got:
                    items[s["id"]] = s
                stats["days"] += 1
            else:
                empty += 1
            time.sleep(0.5)  # Reducem puțin delay-ul pentru că sunt mai multe cereri
        
        if failed:
            stats["error"] = "zile eșuate: " + ", ".join(failed)
        stats["ok"] = stats["days"] > 0 and len(items) > 0
        if not stats["ok"] and not stats["error"]:
            stats["error"] = "răspuns gol"
        
        print(f"  Cine-max: {stats['days']} zile cu proiecții, {empty} zile goale, {len(failed)} eșuate")
    except Exception as e:
        stats["error"] = repr(e)
    stats["count"] = len(items)
    print(f"  Cine-max: {len(items)} proiecții, {stats['days']} zile, ok={stats['ok']}, eroare={stats['error']}")
    print("  Cine-max: etichete 'flag' văzute:", sorted(seen["flags"]) or "-")
    print("  Cine-max: tipuri (format|versiune):", sorted(seen["typ"]))
    print("  Cine-max: coduri action-uid:", sorted(seen["uids"]) or "-")
    if not items:
        raise RuntimeError(stats["error"] or "răspuns gol")
    return list(items.values()), stats


if __name__ == "__main__":
    its, st = scrape_cinemax()
    for s in its[:5]:
        print(s)
