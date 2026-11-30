"""Test Cine-max, runda 4: toate zilele + verifică dacă pagina inițială conține deja ore. Nu modifică site-ul."""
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


def flat(s, n=300):
    return re.sub(r"\s+", " ", s)[:n]


def main():
    global dump
    st, html = req(PAGE, headers={"Accept": "text/html,*/*;q=0.8"})
    log("PAGINA", st, len(html))
    if st is None:
        log("EROARE", html)
        return
    pid = (re.search(r"value=['\"]([^'\"]*)['\"]\s+id=['\"]currentPID['\"]", html) or [None, "452"])[1]
    kino = (re.search(r"value=['\"]([^'\"]*)['\"]\s+id=['\"]kinoUid['\"]", html) or [None, "15"])[1]
    dates = re.findall(r"data-date-full=['\"]([^'\"]+)['\"]", html)
    log("pid=", pid, "kino=", kino, "zile=", dates)
    log("ore în HTML-ul paginii inițiale:", len(re.findall(r"\b\d{1,2}:\d{2}\b", html)))
    for m in list(re.finditer(r"time-list-holder", html))[:2]:
        log("[time-list-holder în HTML]", flat(html[max(0, m.start() - 200):m.start() + 500], 700))
    for m in list(re.finditer(r"day-list", html))[:1]:
        log("[day-list în HTML]", flat(html[m.start():m.start() + 900], 900))
    hdr = {
        "Accept": "*/*", "X-Requested-With": "XMLHttpRequest", "Referer": PAGE, "Origin": BASE,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }
    for day in dates:
        data = {
            "tx_cinemax_ajax[day]": day, "tx_cinemax_ajax[pid]": pid, "tx_cinemax_ajax[missingTechnology]": "",
            "tx_cinemax_ajax[technologySelection]": "", "tx_cinemax_ajax[uid]": "", "tx_cinemax_ajax[viewType]": "timeSection",
            "tx_cinemax_ajax[listType]": "list", "tx_cinemax_ajax[nextDays]": "1", "tx_cinemax_ajax[kino]": kino,
            "tx_cinemax_ajax[specialFilter]": "", "tx_cinemax_ajax[jazykFilter]": "",
        }
        st3, body = req(BASE + "/main-ajax", data, hdr)
        log("POST", day, "->", st3, len(body), "|", flat(body, 120))
        if st3 and len(body) > 500 and not dump:
            dump = body
            log("   -> răspuns bun; ore:", len(re.findall(r"\b\d{1,2}:\d{2}\b", body)), "| href:", len(re.findall(r"href=", body)))
            break
        time.sleep(1)
    # încercare cu ziua în URL (program.js citește parametrul ?day=)
    if not dump and len(dates) > 1:
        st4, h2 = req(PAGE + "&day=" + dates[1], headers={"Accept": "text/html,*/*;q=0.8"})
        log("GET cu ?day=", dates[1], "->", st4, len(h2), "| ore:", len(re.findall(r"\b\d{1,2}:\d{2}\b", h2)))


try:
    main()
except Exception as e:
    log("EROARE GENERALĂ", repr(e))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
text = "\n".join(lines)
if dump:
    text += "\n\n===== RĂSPUNS /main-ajax (primele 24000 caractere) =====\n" + dump[:24000]
with open(OUT, "w", encoding="utf-8") as f:
    f.write(text[:60000])
