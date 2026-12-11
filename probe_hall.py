"""Test unic (runda 3): cum primește pagina de bilete Cine-max sala (api-predaj / websocket). Nu modifică site-ul."""
import html as htmllib
import json
import os
import re
import time
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
OUT = "docs/data/hall_probe.txt"
BASE = "https://tickets.cine-max.ro"
API = "https://api-predaj.cine-max.ro"
lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    lines.append(s)
    print("HALL", s)


def get(url, accept="*/*"):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept, "Origin": BASE, "Referer": BASE + "/"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:
        return None, repr(e)


def flat(s, n=300):
    return re.sub(r"\s+", " ", htmllib.unescape(s))[:n]


def main():
    st, cfg = get(BASE + "/config.js")
    cfg = re.sub(r'(?i)(\w*key\w*\s*:\s*)"[^"]*"', r'\1"***"', cfg)
    log("CONFIG.JS", st, flat(cfg, 2000))
    st, js = get(BASE + "/static/js/main.f117942e.js")
    log("MAIN.JS", st, len(js))
    pats = [r"api-predaj", r"socket", r"\bio\(", r"\.emit\(", r"hall[A-Za-z_]*\s*[:=]", r"audit\w*", r"performance[A-Za-z_]*\s*[:=]", r"\.join\(|subscribe"]
    for p in pats:
        shown, last = 0, -999
        log("##", p)
        for m in re.finditer(p, js, re.I):
            if m.start() - last < 300:
                continue
            last = m.start()
            log("  [ctx]", flat(js[max(0, m.start() - 150):m.start() + 250], 400))
            shown += 1
            if shown >= 4:
                break
    for u in (API + "/", API + "/socket.io/?EIO=4&transport=polling", API + "/socket.io/?EIO=3&transport=polling", API + "/api/performance/102564"):
        st, body = get(u)
        log("TRY", u, "->", st, "|", flat(body, 250))
        time.sleep(0.5)


try:
    main()
except Exception as e:
    log("EROARE GENERALĂ", repr(e))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines)[:15000])
