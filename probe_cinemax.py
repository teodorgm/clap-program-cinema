"""Test unic pentru Cine-max: descoperă cum se încarcă programul. Nu modifică site-ul."""
import http.cookiejar
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta

BASE = "https://www.cine-max.ro"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
OUT = "docs/data/cmx_probe.txt"
KEYS = ["day", "pid", "kino", "viewType", "listType", "nextDays", "technologySelection", "specialFilter", "jazykFilter", "uid"]

lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    lines.append(s)
    print("CMX", s)


jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def get(url, accept="text/html,*/*;q=0.8", extra=None):
    h = {"User-Agent": UA, "Accept": accept, "Accept-Language": "ro-RO,ro;q=0.9"}
    h.update(extra or {})
    req = urllib.request.Request(url, headers=h)
    try:
        with opener.open(req, timeout=30) as r:
            return r.status, r.geturl(), r.headers.get("Content-Type"), r.read().decode("utf-8", "replace")
    except Exception as e:
        return None, url, None, repr(e)


def ctx(text, pos, n=170):
    return re.sub(r"\s+", " ", text[max(0, pos - n):pos + n])


def scan(name, text):
    log(f"--- {name}: {len(text)} caractere")
    for k in KEYS:
        ms = [m.start() for m in re.finditer(r"tx_cinemax_ajax\W{0,6}" + k + r"\b", text)][:2]
        if not ms:
            ms = [m.start() for m in re.finditer(r"\b" + k + r"\b", text)][:1]
        for p in ms:
            log(f"[{k}]", ctx(text, p))
    for p in [m.start() for m in re.finditer(r"main-ajax", text)][:3]:
        log("[main-ajax]", ctx(text, p, 220))


def main():
    page = BASE + "/filme/program?tx_cinemax_cine%5Bcity%5D=15&cHash=e51a555a3b2c4b1317fde162bf3761e4"
    st, final, ct, html = get(page)
    log("PAGINA", st, final, ct, len(html))
    if st is None:
        log("EROARE", html)
        return
    log("cookies:", [c.name for c in jar])

    attrs = {}
    for m in re.finditer(r'\sdata-([\w-]+)="([^"]{0,70})"', html):
        attrs.setdefault(m.group(1), [])
        if len(attrs[m.group(1)]) < 3 and m.group(2) not in attrs[m.group(1)]:
            attrs[m.group(1)].append(m.group(2))
    for k, v in list(attrs.items())[:40]:
        log("[data-attr]", k, v)

    scan("HTML", html)
    for m in list(re.finditer(r"<script[^>]*>(.*?)</script>", html, re.S)):
        body = m.group(1)
        if re.search(r"cinemax|main-ajax|kino", body, re.I):
            log("[script inline]", re.sub(r"\s+", " ", body)[:700])

    srcs = re.findall(r'<script[^>]+src="([^"]+)"', html)
    log("scripturi:", [s for s in srcs if "google" not in s and "gtm" not in s][:20])
    for s in srcs:
        if re.search(r"program|cinemax|main|app", s, re.I) and "google" not in s:
            u = urllib.parse.urljoin(BASE + "/", s)
            st2, _, _, js = get(u, "*/*")
            log("JS", u, st2, len(js))
            if st2:
                scan("JS " + s.split("/")[-1][:40], js)
            time.sleep(0.5)

    today = date.today()
    d = today + timedelta(days=1)
    variants = [d.strftime("%Y-%m-%d"), d.strftime("%d.%m.%Y"), d.strftime("%Y%m%d")]
    for v in variants:
        q = urllib.parse.urlencode({"tx_cinemax_ajax[day]": v, "tx_cinemax_cine[city]": "15"})
        st3, f3, ct3, body = get(BASE + "/main-ajax?" + q, "application/json,text/html,*/*",
                                 {"X-Requested-With": "XMLHttpRequest", "Referer": page})
        log("TRY day=", v, st3, ct3, len(body), "|", re.sub(r"\s+", " ", body)[:300])
        time.sleep(1)


try:
    main()
except Exception as e:
    log("EROARE GENERALĂ", repr(e))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines)[:60000])
