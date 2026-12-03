"""Registrul CNC al certificatelor de clasificare (încărcat manual în repo, folderul registru/).

registru/filme.html  - registrul mare (titlu original, titlu română, clasificare, distribuitor, nr., dată)
registru/arta.html   - filme de artă (adaugă gen, an, producător, durată)
"""
import difflib
import html as htmllib
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "registru")
FILES = [("filme", "filme.html"), ("arta", "arta.html")]


def norm(s):
    s = unicodedata.normalize("NFKD", htmllib.unescape(s or "")).lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _txt(s):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def age_label(raw):
    """'A.P.-12' -> 'AP12', 'N-15' -> 'N15', 'A.G.' -> 'AG'."""
    return re.sub(r"[^A-Za-z0-9]", "", raw or "").upper() or None


def _read(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8", "windows-1250", "iso-8859-2"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _split_orig(orig):
    parts = [p.strip() for p in re.split(r"\s+aka\s+", orig, flags=re.I) if p.strip()]
    return parts or [orig]


def _int(s):
    m = re.search(r"\d+", s or "")
    return int(m.group()) if m else None


def parse_filme(t):
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        g = lambda c: (re.search(r'<td[^>]*class="[^"]*\b' + c + r'\b[^"]*"[^>]*>(.*?)</td>', row, re.S) or [None, ""])[1]
        orig, ro = _txt(g("td-orig")), _txt(g("td-ro"))
        if not orig and not ro:
            continue
        badge = re.search(r'<span[^>]*class="badge[^"]*"[^>]*>(.*?)</span>', row, re.S)
        out.append({"src": "filme", "orig": _split_orig(orig), "ro": ro, "age": age_label(_txt(badge.group(1)) if badge else ""),
                    "year": None, "runtime": None, "genre": None, "nr": _int(_txt(g("td-nr"))), "date": _txt(g("td-data"))})
    return out


def parse_arta(t):
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        cells = [_txt(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)]
        if len(cells) < 8 or not re.fullmatch(r"\d+", cells[6] or ""):
            continue
        out.append({"src": "arta", "orig": _split_orig(cells[0]), "ro": cells[1], "age": None,
                    "year": _int(cells[3]), "runtime": _int(cells[5]), "genre": cells[2], "nr": int(cells[6]), "date": cells[7]})
    return out


class Registry:
    def __init__(self):
        self.entries = []
        self.by_key = {}
        self.tokens = {}
        self.report = []

    def add(self, e):
        self.entries.append(e)
        keys = {norm(e["ro"])} | {norm(o) for o in e["orig"]}
        for k in keys:
            if not k:
                continue
            self.by_key.setdefault(k, []).append(e)
            for tok in k.split():
                if len(tok) >= 4:
                    self.tokens.setdefault(tok, set()).add(k)

    def lookup(self, title, year=None, runtime=None):
        """Întoarce (intrare, tip_potrivire) sau (None, None). Potrivire exactă întâi, apoi aproximativă."""
        k = norm(re.sub(r"\(\d{4}\)", "", title or ""))
        if not k:
            return None, None
        cands, kind = self.by_key.get(k), "exact"
        if not cands:
            pool = set()
            for tok in k.split():
                pool |= self.tokens.get(tok, set()) if len(tok) >= 4 else set()
            best = difflib.get_close_matches(k, sorted(pool), n=1, cutoff=0.88) if pool else []
            if not best:
                return None, None
            cands, kind = self.by_key[best[0]], "aproximativ"

        def score(e):
            s = 0.0
            if year and e["year"]:
                s -= min(abs(year - e["year"]), 10)
            if runtime and e["runtime"]:
                s -= min(abs(runtime - e["runtime"]) / 5, 6)
            d = re.match(r"(\d\d)\.(\d\d)\.(\d{4})", e["date"] or "")
            s += int(d.group(3) + d.group(2) + d.group(1)) / 1e9 if d else 0
            return s
        return max(cands, key=score), kind


_CACHE = {}


def load():
    if "reg" in _CACHE:
        return _CACHE["reg"]
    reg = Registry()
    for name, fn in FILES:
        path = os.path.join(DIR, fn)
        if not os.path.exists(path):
            reg.report.append(f"{fn}: lipsește")
            continue
        t = _read(path)
        rows = parse_filme(t) if name == "filme" else parse_arta(t)
        for e in rows:
            reg.add(e)
        reg.report.append(f"{fn}: {len(rows)} filme")
    dates = [re.match(r"(\d\d)\.(\d\d)\.(\d{4})", e["date"] or "") for e in reg.entries]
    dates = sorted((m.group(3), m.group(2), m.group(1)) for m in dates if m)
    if dates:
        reg.report.append("cel mai recent certificat: " + ".".join(reversed(dates[-1])))
    print("  Registru CNC:", " | ".join(reg.report))
    _CACHE["reg"] = reg
    return reg


if __name__ == "__main__":
    r = load()
    for q in ("Hexe: Regatul magiei", "Badanta", "Minotaur", "Ceva inexistent"):
        e, kind = r.lookup(q)
        print(q, "->", (e["orig"], e["ro"], e["age"], e["year"], kind) if e else None)
