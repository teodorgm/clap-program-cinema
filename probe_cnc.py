"""Test unic: arată cum sunt făcute registrele CNC (filme, filme de artă, patrimoniu). Nu modifică site-ul."""
import html as htmllib
import os
import re
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
OUT = "docs/data/cnc_probe.txt"
HUB = "https://cnc.gov.ro/?page_id=53089"
KNOWN = [
    "https://cnc.gov.ro/wp-content/uploads/2026/11/filme_261124.html",
    "https://cnc.gov.ro/wp-content/uploads/2026/11/filme_de_arta.html",
    "https://cnc.gov.ro/wp-content/uploads/2026/08/filme_patrimoniu_2608.html",
]
lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    lines.append(s)
    print("CNC", s)


def get(url):
    last = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ro-RO,ro;q=0.9"})
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = r.read()
                cs = r.headers.get_content_charset() or "utf-8"
                return r.status, r.geturl(), r.headers.get("Content-Type"), cs, raw
        except Exception as e:
            last = repr(e)
            time.sleep(2)
    return None, url, None, None, last


def text(raw, cs):
    for enc in (cs, "utf-8", "windows-1250", "iso-8859-2"):
        try:
            t = raw.decode(enc)
            if "\ufffd" not in t:
                return t, enc
        except Exception:
            pass
    return raw.decode("utf-8", "replace"), "utf-8(replace)"


def clean(s, n=70):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s))).strip()[:n]


def describe(url):
    st, final, ct, cs, raw = get(url)
    log("=====", url)
    if st is None:
        log("EROARE:", raw)
        return
    t, enc = text(raw, cs)
    log("status", st, "| tip", ct, "| bytes", len(raw), "| decodat ca", enc, "| final", final)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I)
    log("tabele:", len(re.findall(r"<table", t, re.I)), "| rânduri <tr>:", len(rows))
    for i, r in enumerate(rows[:5]):
        cells = [clean(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S | re.I)]
        log(f"[rând {i}]", cells)
    if not rows:
        log("[text fără etichete, primele 800 caractere]", clean(t, 800))
    for kw in ("Faust", "Hexe", "Micul mamut"):
        m = re.search(kw, t)
        if m:
            seg = t[max(0, m.start() - 250):m.start() + 350]
            log(f"[context {kw}]", clean(seg, 500))


def main():
    st, final, ct, cs, raw = get(HUB)
    log("HUB", HUB, "->", st, "| bytes", len(raw) if st else raw)
    found = []
    if st:
        t, enc = text(raw, cs)
        links = re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', t, re.S | re.I)
        log("linkuri totale în pagină:", len(links))
        for href, label in links:
            blob = (href + " " + clean(label, 80)).lower()
            if re.search(r"filme|patrimoniu|arta|\.html|registru|clasific", blob):
                u = urllib.parse.urljoin(HUB, htmllib.unescape(href))
                if u not in [x[0] for x in found]:
                    found.append((u, clean(label, 80)))
        for u, lab in found[:25]:
            log("[link candidat]", u, "|", lab)
    urls = list(KNOWN)
    for u, _ in found:
        if re.search(r"\.html?$", u, re.I) and u not in urls and len(urls) < 6:
            urls.append(u)
    for u in urls:
        describe(u)
        time.sleep(1)


try:
    main()
except Exception as e:
    log("EROARE GENERALĂ", repr(e))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines)[:15000])
