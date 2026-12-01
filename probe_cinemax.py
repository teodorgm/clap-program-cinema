"""Test Cine-max, runda 6: salvează doar un eșantion mic de filme din răspuns. Nu modifică site-ul."""
import http.cookiejar
import os
import re
import time
import urllib.parse
import urllib.request

BASE = "https://www.cine-max.ro"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
OUT = "docs/data/cmx_probe.txt"
PAGE = BASE + "/filme/program?tx_cinemax_cine%5Bcity%5D=15&cHash=e51a555a3b2c4b1317fde162bf3761e4"

lines = []
dump = ""
picked_day = ""


def log(*a):
    s = " ".join(str(x) for x in a)
    lines.append(s)
    print("CMX", s)


jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def req(url, data=None, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "ro-RO,ro;q=0.9"}
    h.update(headers or {})
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    r = urllib.request.Request(url, data=body, headers=h)
    try:
        with opener.open(r, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except Exception as e:
        return None, repr(e)


def flat(s, n=300):
    return re.sub(r"\s+", " ", s)[:n]


def main():
    global dump, picked_day
    st, html = req(PAGE, headers={"Accept": "text/html,*/*;q=0.8"})
    log("PAGINA", st, len(html))
    if st is None:
        log("EROARE", html)
        return
    pid = (re.search(r"value=['\"]([^'\"]*)['\"]\s+id=['\"]currentPID['\"]", html) or [None, "452"])[1]
    kino = (re.search(r"value=['\"]([^'\"]*)['\"]\s+id=['\"]kinoUid['\"]", html) or [None, "15"])[1]
    dates = re.findall(r"data-date-full=['\"]([^'\"]+)['\"]", html)
    log("pid=", pid, "kino=", kino, "zile=", dates)
    hdr = {
        "Accept": "*/*", "X-Requested-With": "XMLHttpRequest", "Referer": BASE + "/filme/program", "Origin": BASE,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }

    def post(day, extra_cookie=False):
        data = {
            "tx_cinemax_ajax[day]": day, "tx_cinemax_ajax[pid]": pid, "tx_cinemax_ajax[missingTechnology]": "",
            "tx_cinemax_ajax[technologySelection]": "", "tx_cinemax_ajax[uid]": "", "tx_cinemax_ajax[viewType]": "filterResults",
            "tx_cinemax_ajax[listType]": "list", "tx_cinemax_ajax[nextDays]": "1", "tx_cinemax_ajax[kino]": kino,
            "tx_cinemax_ajax[specialFilter]": "", "tx_cinemax_ajax[jazykFilter]": "",
        }
        h = dict(hdr)
        if extra_cookie:
            h["Cookie"] = "; ".join(f"{c.name}={c.value}" for c in jar) + "; viewType=list"
        return req(BASE + "/main-ajax", data, h)

    order = [d for d in (dates[2:3] + dates[1:2] + dates[0:1]) if d]
    for day in order:
        for ec in (False, True):
            st3, body = post(day, ec)
            log("POST", day, "cookie_viewType=", ec, "->", st3, len(body))
            if st3 and len(body) > 500:
                dump, picked_day = body, day
                break
            time.sleep(1)
        if dump:
            break
    if not dump:
        return

    blocks = [b for b in dump.split("<!--List Item-->") if "time-list" in b]
    links = re.findall(r"tickets\.cine-max\.ro/cinema-veranda/(\d+)", dump)
    log("ziua:", picked_day, "| filme:", len(blocks), "| linkuri de bilet:", len(links), "| ore:", len(re.findall(r'class="time"', dump)))

    def n_times(b):
        return len(re.findall(r'class="time"', b))

    picks = []

    def add(b, why):
        if b is not None and all(b is not x[1] for x in picks):
            picks.append((why, b))

    if blocks:
        add(blocks[0], "primul film")
        add(max(blocks, key=n_times), "cele mai multe ore")
    for key, why in [(r"\b3D\b", "3D"), (r"DUB|dublat", "dublat"), (r"IMAX", "IMAX"), (r"\bVIP\b", "VIP"),
                     (r"sold|epuiz", "sold out"), (r"avanpremier", "avanpremieră")]:
        add(next((b for b in blocks if re.search(key, b, re.I)), None), why)

    out = []
    for why, b in picks[:8]:
        f = re.sub(r"\s+", " ", b)
        f = re.sub(r"<p>.*?</p>", "<p>…</p>", f)
        f = re.sub(r"<svg.*?</svg>", "<svg…>", f)
        out.append(f"##### {why} #####\n" + f[:3500])
    return out


samples = None
try:
    samples = main()
except Exception as e:
    log("EROARE GENERALĂ", repr(e))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
text = "\n".join(lines)
if samples:
    text += "\n\n===== EȘANTION DE FILME =====\n" + "\n\n".join(samples)
with open(OUT, "w", encoding="utf-8") as f:
    f.write(text[:40000])
