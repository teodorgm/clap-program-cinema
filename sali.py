"""Registrul sălilor de cinema (CNC): dimensiunea ecranului pentru fiecare proiecție.

Fișier în repo: registru/sali.html (pagina salvată din registru; datele sunt într-o listă JSON cu chei c, l, d, s, n, dt).
Fiecare proiecție primește (dacă se găsește sala):
  s["sz"]  = 1..4  (mic, mediu, mare, imens)   s["szt"] = text pentru tooltip, ex. "Sala 9 · 13,4 × 5,8 m"
"""
import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "registru", "sali.html")

# praguri pe aria ecranului, în m² (mic < 45 <= mediu < 75 <= mare < 150 <= imens)
LIMITS = (45, 75, 150)

# nume alternative pentru potrivirea cinematografelor noastre cu registrul (după cheia din date)
ALIASES = {
    "apollo111": ["apollo 111", "apollo111"],
    "muzeu": ["studioul horia bernea"],  # fără "GRADINA" (proiecții în aer liber, vara)
    "elvire": ["elvire popesco", "elvire"],
}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


def parse_dims(d):
    """'5.8mX13.4m' (înălțime × lățime la Cinema City) sau '12mX6.48m' (lățime × înălțime): lățimea e numărul mai mare."""
    nums = re.findall(r"(\d+(?:[.,]\d+)?)\s*m", d or "", re.I)
    if len(nums) < 2:
        return None
    a, b = (float(x.replace(",", ".")) for x in nums[:2])
    return max(a, b), min(a, b)


def size_class(area):
    return 1 + sum(area >= t for t in LIMITS)


def read_records(text):
    out = []
    for m in re.finditer(r'\{\s*"c"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"l"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"d"\s*:\s*"((?:[^"\\]|\\.)*)"', text):
        try:
            name, loc, dims = (json.loads('"' + g + '"') for g in m.groups())
        except Exception:
            continue
        wh = parse_dims(dims)
        if not wh:
            continue
        hm = re.search(r"\bSALA\s+(?:VIP\s*)?(\d+)", name, re.I)
        out.append({"name": name, "norm": norm(name), "loc": loc, "dims": dims, "w": wh[0], "h": wh[1], "area": wh[0] * wh[1],
                    "hall": int(hm.group(1)) if hm and "VIP" not in name.upper() else None,
                    "vip": bool(re.search(r"VIP", name, re.I))})
    return out


def load_registry():
    if not os.path.exists(PATH):
        print("  Săli: registru/sali.html lipsește (sar peste).")
        return []
    raw = open(PATH, "rb").read()
    for enc in ("utf-8", "windows-1250"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    recs = read_records(text)
    print(f"  Săli: {len(recs)} înregistrări citite din registru/sali.html")
    return recs


def candidates(recs, key, cinema):
    if key in ALIASES:
        names = list(ALIASES[key])  # cu alias definit se folosesc DOAR aliasurile
    else:
        names = [norm(cinema.get("short")), norm(cinema.get("name"))]
    names = [n for n in names if len(n) >= 3]
    out = []
    for r in recs:
        rn = r["norm"]
        if any(n in rn or n.replace(" ", "") in rn.replace(" ", "") for n in names):
            out.append(r)
    return out


def label(r):
    m = re.search(r"(SALA.*|AUD.*)$", r["name"], re.I)
    return f"{m.group(1).title() if m else r['name']} · {str(round(r['w'], 1)).replace('.', ',')} × {str(round(r['h'], 1)).replace('.', ',')} m"


def annotate(screenings, cinemas):
    recs = load_registry()
    if not recs:
        return
    per = {}
    for key, c in cinemas.items():
        cands = candidates(recs, key, c)
        by_hall = {r["hall"]: r for r in cands if r["hall"] is not None}
        per[key] = (cands, by_hall)
    stats = {}
    miss = {}
    for s in screenings:
        key = s.get("cinema")
        if key not in per:
            continue
        cands, by_hall = per[key]
        st = stats.setdefault(key, [0, 0])
        st[1] += 1
        r = None
        hm = re.search(r"\d+", str(s.get("hall") or ""))
        tech = s.get("tech") or []
        if hm and int(hm.group()) in by_hall:
            r = by_hall[int(hm.group())]
        elif key == "cinemax" and "UltraX" in tech and 1 in by_hall:
            r = by_hall[1]  # sala ULTRA-X de la Veranda e "AUD 1" (după config-ul paginii lor de bilete)
        elif key == "cinemax" and "VIP" in tech and any(x["vip"] for x in cands):
            r = next(x for x in cands if x["vip"])  # VIP 1 și VIP 2 au aceleași dimensiuni
        elif len(cands) == 1:
            r = cands[0]
        if r:
            s["sz"], s["szt"] = size_class(r["area"]), label(r)
            st[0] += 1
        else:
            miss.setdefault(key, set()).add(str(s.get("hall") or "-"))
    for key, (ok, tot) in sorted(stats.items()):
        extra = f" | fără sală: {sorted(miss.get(key, []))[:6]}" if miss.get(key) else ""
        print(f"  Săli {cinemas[key].get('short') or key}: {ok}/{tot} proiecții cu dimensiune ({len(per[key][0])} săli în registru){extra}")
