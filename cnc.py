"""Registrul CNC al certificatelor de clasificare (încărcat manual în repo, folderul registru/).

registru/filme.html  - registrul mare (titlu original, titlu română, clasificare, distribuitor, nr., dată)
registru/arta.html   - filme de artă (adaugă gen, an, producător, durată)
"""
import difflib
import html as htmllib
import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "registru")
FILES = [("filme", "filme.html"), ("arta", "arta.html")]

_TRANS = str.maketrans({
    "ß": "ss", "ø": "o", "Ø": "o", "ł": "l", "Ł": "l",
    "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe", "đ": "d", "Đ": "d",
})


def norm(s):
    s = htmllib.unescape(s or "").translate(_TRANS)
    s = unicodedata.normalize("NFKD", s).lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _txt(s):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", str(s or "")))).strip()


def age_label(raw):
    """Uniformizează clasificările: 'A.P.-12' / 'AP12' -> 'AP-12', 'N-15' -> 'N-15', 'I.M.-18' -> 'IM-18', 'A.G.' -> 'AG'."""
    s = _txt(raw)
    if not s:
        return None
    if re.fullmatch(r"\d{1,2}\+", s):
        return s
    c = re.sub(r"[^A-Za-z0-9]", "", s).upper()
    return {"AG": "AG", "AP12": "AP-12", "N15": "N-15", "IM18": "IM-18"}.get(c, c or None)


def _read(path):
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8", "windows-1250", "iso-8859-2"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _split_orig(orig):
    raw = _txt(orig)
    if not raw:
        return []
    parts = [p.strip() for p in re.split(r"\s+aka\s+|\s+/\s+", raw, flags=re.I) if p.strip()]
    return parts or [raw]


def _int(s):
    m = re.search(r"\d+", str(s or ""))
    return int(m.group()) if m else None


def _date_ymd(s):
    """Extrage (YYYY, MM, DD) din DD.MM.YYYY, DD/MM/YYYY sau YYYY-MM-DD."""
    s = _txt(s)
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", s)
    if m:
        return int(m.group(3)), int(m.group(2)), int(m.group(1))
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    return None


def _extract_records_json(html_text):
    """Extrage array-ul ALL_RECORDS (sau cel mai mare array JSON din <script>) din filme.html."""
    decoder = json.JSONDecoder()
    m = re.search(r"\bALL_RECORDS\s*=\s*(\[)", html_text)
    if m:
        try:
            arr, _ = decoder.raw_decode(html_text, m.start(1))
            if isinstance(arr, list) and arr:
                return arr
        except json.JSONDecodeError:
            pass

    best = None
    for script in re.findall(r"<script[^>]*>(.*?)</script>", html_text, re.S | re.I):
        if len(script) < 20000:
            continue
        for mm in re.finditer(r"(?:=\s*|:\s*|^\s*)\[\s*[\[\{]", script):
            start = script.find("[", mm.start())
            try:
                arr, _ = decoder.raw_decode(script, start)
                if isinstance(arr, list) and (best is None or len(arr) > len(best)):
                    best = arr
            except json.JSONDecodeError:
                continue
    return best


def _row_from_record(item):
    if not isinstance(item, dict):
        return None
    orig = item.get("TITLUL_ORIGINAL")
    ro = item.get("TITLUL_ROMÂNĂ")
    age = item.get("CLASIFICARE")
    nr = item.get("NR_CERTIFICAT")
    dt = item.get("DATA_CLASIFICARE")

    # Fallback dacă CNC schimbă vreodată numele cheilor (cu/fără diacritice)
    if orig is None and ro is None:
        nk = {norm(k): v for k, v in item.items()}
        orig = nk.get("titlul original") or nk.get("titlu original") or nk.get("original") or ""
        ro = nk.get("titlul romana") or nk.get("titlu romana") or nk.get("romana") or ""
        age = nk.get("clasificare") or nk.get("age") or ""
        nr = nk.get("nr certificat") or nk.get("nr") or nk.get("numar")
        dt = nk.get("data clasificare") or nk.get("data") or ""

    orig_s, ro_s = _txt(orig), _txt(ro)
    if not orig_s and not ro_s:
        return None
    return {
        "src": "filme",
        "orig": _split_orig(orig_s),
        "ro": ro_s,
        "age": age_label(age),
        "year": None,
        "runtime": None,
        "genre": None,
        "nr": _int(nr),
        "date": _txt(dt),
    }


def parse_filme(t):
    arr = _extract_records_json(t)
    if arr:
        parsed = [r for x in arr if (r := _row_from_record(x))]
        if parsed:
            return parsed

    # Fallback: tabel HTML static (<tr>)
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        def g(c):
            m = re.search(r'<td[^>]*class=["\'][^"\']*\b' + c + r'\b[^"\']*["\'][^>]*>(.*?)</td>', row, re.S | re.I)
            return m.group(1) if m else ""

        orig, ro = _txt(g("td-orig")), _txt(g("td-ro"))
        if not orig and not ro:
            continue
        badge = re.search(r'<span[^>]*class=["\']badge[^"\']*["\'][^>]*>(.*?)</span>', row, re.S | re.I)
        out.append({
            "src": "filme",
            "orig": _split_orig(orig),
            "ro": ro,
            "age": age_label(_txt(badge.group(1)) if badge else ""),
            "year": None,
            "runtime": None,
            "genre": None,
            "nr": _int(_txt(g("td-nr"))),
            "date": _txt(g("td-data")),
        })
    return out


def parse_arta(t):
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        cells = [_txt(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)]
        if len(cells) < 8 or not re.fullmatch(r"\d+", cells[6] or ""):
            continue
        out.append({
            "src": "arta",
            "orig": _split_orig(cells[0]),
            "ro": cells[1],
            "age": None,
            "year": _int(cells[3]),
            "runtime": _int(cells[5]),
            "genre": cells[2],
            "nr": int(cells[6]),
            "date": cells[7],
        })
    return out

_ROMAN = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"}


def _fuzzy_ok(a, b):
    """Potrivire aproximativă doar dacă diferă un singur cuvânt, foarte asemănător; numerele trebuie să coincidă."""
    ta, tb = a.split(), b.split()
    nums = lambda ts: [t for t in ts if t.isdigit() or t in _ROMAN]
    if nums(ta) != nums(tb):
        return False
    wa = [t for t in ta if t not in tb]
    wb = [t for t in tb if t not in ta]
    if not wa and not wb:
        return True
    if len(wa) != 1 or len(wb) != 1:
        return False
    x, y = wa[0], wb[0]
    return len(x) >= 4 and len(y) >= 4 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.8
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
            toks = k.split()
            idx_toks = [tok for tok in toks if len(tok) >= 4] or [tok for tok in toks if len(tok) >= 2]
            for tok in idx_toks:
                self.tokens.setdefault(tok, set()).add(k)

    def _find_candidates(self, title):
        k = norm(re.sub(r"\(\d{4}\)", "", title or ""))
        if not k:
            return [], None
        if k in self.by_key:
            return self.by_key[k], "exact"
        toks = k.split()
        qtoks = [tok for tok in toks if len(tok) >= 4] or [tok for tok in toks if len(tok) >= 2]
        pool = set()
        for tok in qtoks:
            pool |= self.tokens.get(tok, set())
        best = [b for b in difflib.get_close_matches(k, sorted(pool), n=5, cutoff=0.88) if _fuzzy_ok(k, b)] if pool else []
        if not best:
            return [], None
        return self.by_key[best[0]], "aproximativ"

    @staticmethod
    def _score_entry(e, years=(), runtimes=()):
        s = 0.0
        if years and e["year"]:
            diff = min(abs(y - e["year"]) for y in years)
            if diff == 0:
                s += 4.0
            elif diff == 1:
                s += 2.0
            else:
                s -= min(diff, 10)
        if runtimes and e["runtime"]:
            diff = min(abs(r - e["runtime"]) for r in runtimes)
            if diff <= 4:
                s += 3.0
            elif diff <= 8:
                s += 1.0
            else:
                s -= min(diff / 5.0, 6.0)
        ymd = _date_ymd(e["date"])
        if ymd:
            s += (ymd[0] * 10000 + ymd[1] * 100 + ymd[2]) / 1e9
            if years and ymd[0] < min(years) - 1:
                s -= 5.0
        return s

    def lookup(self, title, year=None, runtime=None, require_age=False):
        """Întoarce (intrare, tip_potrivire) sau (None, None). Potrivire exactă întâi, apoi aproximativă."""
        cands, kind = self._find_candidates(title)
        if not cands:
            return None, None
        if require_age:
            with_age = [e for e in cands if e.get("age")]
            if with_age:
                cands = with_age
        ys = [year] if year else []
        rs = [runtime] if runtime else []
        return max(cands, key=lambda e: self._score_entry(e, ys, rs)), kind

    def enrich(self, titles, years=(), runtimes=()):
        """Combină informațiile din filme.html și arta.html pentru variantele aceluiași film."""
        exact_cands, fuzzy_cands = [], []
        for t in titles:
            cands, kind = self._find_candidates(t)
            if kind == "exact":
                exact_cands.extend(cands)
            elif kind == "aproximativ":
                fuzzy_cands.extend(cands)
        cands, kind = (exact_cands, "exact") if exact_cands else (fuzzy_cands, "aproximativ")
        if not cands:
            return None

        by_src = {"filme": [], "arta": []}
        seen_ids = set()
        for e in cands:
            eid = id(e)
            if eid in seen_ids:
                continue
            seen_ids.add(eid)
            by_src.setdefault(e["src"], []).append(e)

        best_filme = max(by_src["filme"], key=lambda e: self._score_entry(e, years, runtimes)) if by_src["filme"] else None
        best_arta = max(by_src["arta"], key=lambda e: self._score_entry(e, years, runtimes)) if by_src["arta"] else None
        primary = best_filme or best_arta

        orig_titles, ro_titles = [], []
        for src_e in (best_filme, best_arta):
            if not src_e:
                continue
            for o in src_e["orig"]:
                if o and o not in orig_titles:
                    orig_titles.append(o)
            if src_e["ro"] and src_e["ro"] not in ro_titles:
                ro_titles.append(src_e["ro"])

        cert_years = [ymd[0] for e in (best_filme, best_arta) if e and (ymd := _date_ymd(e["date"]))]
        return {
            "kind": kind,
            "orig": orig_titles,
            "ro": ro_titles,
            "age": best_filme["age"] if best_filme else None,
            "year": (best_arta or primary)["year"],
            "runtime": (best_arta or primary)["runtime"],
            "genre": (best_arta or primary)["genre"],
            "cert_year": max(cert_years) if cert_years else None,
        }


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
    dates = sorted(ymd for e in reg.entries if (ymd := _date_ymd(e["date"])))
    if dates:
        reg.report.append(f"cel mai recent certificat: {dates[-1][2]:02d}.{dates[-1][1]:02d}.{dates[-1][0]}")
    print("  Registru CNC:", " | ".join(reg.report))
    _CACHE["reg"] = reg
    return reg


if __name__ == "__main__":
    r = load()
    for q in ("Hexe: Regatul magiei", "Badanta", "Minotaur", "Ceva inexistent"):
        e, kind = r.lookup(q)
        print(q, "->", (e["orig"], e["ro"], e["age"], e["year"], kind) if e else None)
