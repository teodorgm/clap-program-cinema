"""Test unic: caută numărul sălii pe paginile de bilete Cine-max. Nu modifică site-ul."""
import html as htmllib
import json
import os
import re
import time
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
OUT = "docs/data/hall_probe.txt"
lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    lines.append(s)
    print("HALL", s)


def get(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ro-RO,ro;q=0.9"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.geturl(), r.read().decode("utf-8", "replace")
    except Exception as e:
        return None, url, repr(e)


def flat(s, n=300):
    return re.sub(r"\s+", " ", htmllib.unescape(s))[:n]


def main():
    data = json.load(open("docs/data/screenings.json", encoding="utf-8"))
    cm = [s for s in data["screenings"] if s.get("cinema") == "cinemax" and "tickets.cine-max.ro" in (s.get("url") or "")]
    cm.sort(key=lambda s: (s["date"], s["time"]))
    picks, seen_titles = [], set()
    for s in cm:
        if s["title"] not in seen_titles:
            seen_titles.add(s["title"])
            picks.append(s)
        if len(picks) >= 5:
            break
    log("Cine-max proiecții în date:", len(cm), "| testez:", len(picks))
    for s in picks:
        st, final, body = get(s["url"])
        log("=====", s["date"], s["time"], s["title"], "|", s["url"])
        if st is None:
            log("EROARE:", body)
            continue
        log("status", st, "| final", final, "| bytes", len(body))
        t = re.search(r"<title>(.*?)</title>", body, re.S | re.I)
        log("title:", flat(t.group(1), 120) if t else "-")
        hits, last = 0, -999
        for m in re.finditer(r"(?i)\b(sala|hall|auditorium|screen|ecran)\b", body):
            if m.start() - last < 250:
                continue
            last = m.start()
            log("[ctx]", flat(body[max(0, m.start() - 120):m.start() + 160], 280))
            hits += 1
            if hits >= 6:
                break
        for m in list(re.finditer(r'"(?:hall|sala|auditorium|screen)\w*"\s*:\s*"?[^,}"]{1,40}', body, re.I))[:5]:
            log("[json]", m.group(0))
        if not hits:
            log("[text fără etichete, primele 400 caractere]", flat(re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S | re.I), 400))
        time.sleep(1)


try:
    main()
except Exception as e:
    log("EROARE GENERALĂ", repr(e))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines)[:14000])
