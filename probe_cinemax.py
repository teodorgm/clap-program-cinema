"""Test Cine-max, runda 2: face un POST real la /main-ajax cu valorile găsite în pagină. Nu modifică site-ul."""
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


def flat(s, n=400):
    return re.sub(r"\s+", " ", s)[:n]


def main():
    global dump
    st, html = req(PAGE, headers={"Accept": "text/html,*/*;q=0.8"})
    log("PAGINA", st, len(html))
    if st is None:
        log("EROARE", html)
        return

    # 1) toate câmpurile ascunse din pagină
    hid = re.findall(r"<input[^>]*type=['\"]hidden['\"][^>]*>", html, re.I)
    for t in hid[:40]:
        log("[hidden]", flat(t, 200))

    # 2) cum apar variabilele cheie în HTML
    for name in ["currentPID", "kinoUid", "nextDays", "listType", "dateFull", "filmUid"]:
        for m in list(re.finditer(name, html))[:2]:
            log(f"[html {name}]", flat(html[max(0, m.start() - 150):m.start() + 200], 350))

    # 3) zilele din pagină (format exact)
    dates = re.findall(r"data-date-full=['\"]([^'\"]+)['\"]", html)
    log("zile:", dates)

    # 4) program.js: ce se află înaintea primului $.ajax
    js_src = re.findall(r"<script[^>]+src=['\"]([^'\"]*program\.js[^'\"]*)['\"]", html)
    js = ""
    if js_src:
        st2, js = req(urllib.parse.urljoin(BASE + "/", js_src[0]), headers={"Accept": "*/*"})
        log("program.js", st2, len(js))
        i = js.find("url: '/main-ajax'")
        if i > 0:
            log("[JS înainte de ajax]", flat(js[max(0, i - 2200):i], 2200))
        for name in ["currentPID", "nextDays", "listType", "dateFull"]:
            for m in list(re.finditer(name + r"\s*=", js))[:2]:
                log(f"[js {name}=]", flat(js[max(0, m.start() - 120):m.start() + 220], 340))

    # 4b) valorile pe care le încercăm
    def hv(i):
        m = re.search(r"id=['\"]" + i + r"['\"][^>]*value=['\"]([^'\"]*)['\"]", html) or \
            re.search(r"value=['\"]([^'\"]*)['\"][^>]*id=['\"]" + i + r"['\"]", html)
        return m.group(1) if m else None

    pid = hv("currentPID")
    if pid is None:
        m = re.search(r"currentPID\s*=\s*['\"]?(\w+)", html + js)
        pid = m.group(1) if m else ""
    kino = hv("kinoUid") or "15"
    log("valori găsite: pid=", repr(pid), "kino=", repr(kino))

    if len(dates) < 2:
        log("Nu am găsit zilele; mă opresc.")
        return
    global_headers = {
        "Accept": "*/*", "X-Requested-With": "XMLHttpRequest", "Referer": PAGE, "Origin": BASE,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }
    for day in dates[:2]:
        for nd in ["", "0"]:
            data = {
                "tx_cinemax_ajax[day]": day, "tx_cinemax_ajax[pid]": pid, "tx_cinemax_ajax[missingTechnology]": "",
                "tx_cinemax_ajax[technologySelection]": "", "tx_cinemax_ajax[uid]": "", "tx_cinemax_ajax[viewType]": "list",
                "tx_cinemax_ajax[listType]": "list", "tx_cinemax_ajax[nextDays]": nd, "tx_cinemax_ajax[kino]": kino,
                "tx_cinemax_ajax[specialFilter]": "", "tx_cinemax_ajax[jazykFilter]": "",
            }
            st3, body = req(BASE + "/main-ajax", data, global_headers)
            log("POST zi=", day, "nextDays=", repr(nd), "->", st3, len(body), "|", flat(body, 200))
            if st3 and len(body) > 500 and not dump:
                dump = body
                log("ORE găsite în răspuns:", len(re.findall(r"\b\d{1,2}:\d{2}\b", body)), "| linkuri:", len(re.findall(r"href=", body)))
            time.sleep(1)
            if dump:
                break
        if dump:
            break


try:
    main()
except Exception as e:
    log("EROARE GENERALĂ", repr(e))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
text = "\n".join(lines)
if dump:
    text += "\n\n===== RĂSPUNS COMPLET /main-ajax (primele 45000 caractere) =====\n" + dump[:45000]
with open(OUT, "w", encoding="utf-8") as f:
    f.write(text[:100000])
