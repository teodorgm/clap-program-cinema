"""Test unic (runda 2): cum își ia pagina de bilete Cine-max datele (sala). Nu modifică site-ul."""
import html as htmllib
import json
import os
import re
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
OUT = "docs/data/hall_probe.txt"
BASE = "https://tickets.cine-max.ro"
lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    lines.append(s)
    print("HALL", s)


def get(url, accept="text/html,*/*"):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept, "Accept-Language": "ro-RO,ro;q=0.9"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:
        return None, repr(e)


def flat(s, n=300):
    return re.sub(r"\s+", " ", htmllib.unescape(s))[:n]


def main():
    data = json.load(open("docs/data/screenings.json", encoding="utf-8"))
    cm = [s for s in data["screenings"] if s.get("cinema") == "cinemax" and "tickets.cine-max.ro" in (s.get("url") or "")]
    cm.sort(key=lambda s: (s["date"], s["time"]))
    if not cm:
        log("nu am proiecții Cine-max")
        return
    s0 = cm[0]
    pid = re.search(r"/(\d+)$", s0["url"]).group(1)
    st, page = get(s0["url"])
    log("PAGINA", s0["url"], st, len(page))
    log("HTML COMPLET:", flat(page, 1500))
    srcs = re.findall(r'<script[^>]+src="([^"]+)"', page)
    log("scripturi:", srcs)
    keyw = r"(?i)(api[/\"'`]|/api|fetch\(|axios|XMLHttpRequest|performance|hall|sala\b|auditorium|screen\b|\.ajax)"
    for src in srcs:
        u = urllib.parse.urljoin(BASE + "/", src)
        if "google" in u or "gtag" in u:
            continue
        st2, js = get(u, "*/*")
        log("--- JS", u, st2, len(js))
        if st2 is None:
            continue
        urls = sorted(set(re.findall(r"[\"'`](/?(?:api|rest|ajax|performance|order|booking)[A-Za-z0-9_\-/{}.:?=&$]*)[\"'`]", js)))[:25]
        log("[url-uri găsite în JS]", urls)
        shown, last = 0, -999
        for m in re.finditer(keyw, js):
            if m.start() - last < 220:
                continue
            last = m.start()
            log("[ctx]", flat(js[max(0, m.start() - 100):m.start() + 160], 260))
            shown += 1
            if shown >= 8:
                break
        time.sleep(1)
    for path in ("/api/order/%s", "/api/performance/%s", "/api/performances/%s", "/api/screening/%s", "/api/event/%s", "/api/v1/performance/%s"):
        u = BASE + path % pid
        st3, body = get(u, "application/json,*/*")
        log("TRY", u, "->", st3, "|", flat(body, 220))
        time.sleep(0.5)


try:
    main()
except Exception as e:
    log("EROARE GENERALĂ", repr(e))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines)[:15000])
