# Tasks - CLAP Cinema Program

## Context General
Acest proiect scrapuiește programul de cinema din București și îl prezintă într-o interfață web.
- **Limbaj:** Python 3.x
- **Framework:** Scraping simplu cu urllib + regex, fără Selenium
- **Output:** JSON în `docs/data/screenings.json`
- **Site:** `docs/index.html` (static)

---

## TASK 1: Adăugare prețuri Cinema City

### Obiectiv
Extrage prețurile din PDF-urile Cinema City și integrează-le în scraper pentru fiecare cinema (AFI, Mega Mall, Park Lake, Sun Plaza).

### Context
- Cinema City are PDF-uri cu prețuri pe fiecare cinema (descoperite dinamic din paginile `cinemacity.ro/cinemas/...` prin `class="file-pdf"`):
  - AFI (`1806`): https://www.cinemacity.ro/magnoliaPublic/dam/jcr:4157db3d-9361-425a-888f-2a69534e2df7
  - Mega Mall (`1818`): https://www.cinemacity.ro/magnoliaPublic/dam/jcr:5862bf54-e64a-4330-8dce-1d3449f4da90
  - Park Lake (`1824`): https://www.cinemacity.ro/magnoliaPublic/dam/jcr:d9ec8b86-e8c1-47fc-a251-59a0641728be
  - Sun Plaza (`1807`): https://www.cinemacity.ro/magnoliaPublic/dam/jcr:e860c0e4-cae9-43c0-922c-d88c128c1e16
- PDF-urile au text selectabil (pot fi procesate cu PyPDF2/pdfplumber)
- Există și imagini relevante în PDF

### Cerințe

#### 1.1: Script extragere prețuri din PDF
**Fișier nou:** `extract_cinemacity_prices.py`

**Input:**
- Link-uri către PDF-uri Cinema City (hardcodate sau dintr-un config)
- Lista cinematografelor: AFI (1806), Mega Mall (1818), Park Lake (1824), Sun Plaza (1807)

**Procesare:**
- Download PDF
- Extragere text cu pdfplumber sau PyPDF2
- Parsare structură prețuri:
  - **Categorii de vârstă:** Adult, Student, Pensionar, Copil
  - **Formate:** 2D, 3D, IMAX, 4DX, VIP, Infinity Vision, Dolby Atmos
  - **Zile speciale:** Marți (preț redus - scris în PDF)
  - **Conținut alternativ:** Filme-concert, evenimente speciale (preț distinct)
- Pentru fiecare combinație, extrage **min și max** (prețurile variază pe loc în sală)

**Output:**
JSON structurat astfel:
```json
{
  "1806": {
    "name": "AFI Cotroceni",
    "prices": {
      "2d": {
        "adult": {"min": 25, "max": 35},
        "student": {"min": 20, "max": 30},
        "pensioner": {"min": 20, "max": 30},
        "child": {"min": 20, "max": 30}
      },
      "3d": {
        "adult": {"min": 30, "max": 40},
        ...
      },
      "imax": {...},
      "4dx": {...},
      "vip": {...}
    },
    "special_days": {
      "tuesday": {
        "2d": {"adult": {"min": 20, "max": 28}, ...},
        ...
      }
    },
    "alternative_content": {
      "2d": {"adult": {"min": 35, "max": 50}, ...}
    }
  },
  "1818": {...},
  ...
}
```

Salvează în: `cinemacity_prices.json`

**Note:**
- Dacă extragerea automată eșuează parțial, lasă comentarii unde e nevoie de verificare manuală
- Testează cu cele 2 PDF-uri date ca exemple

---

#### 1.2: Integrare prețuri în cinemacity.py

**Fișier modificat:** `cinemacity.py`

**Modificări:**
1. La începutul fișierului, încarcă `cinemacity_prices.json`:
```python
PRICES = load_prices("cinemacity_prices.json")
```

2. În funcția `scrape_cinema()`, pentru fiecare proiecție, determină prețul bazat pe:
   - Cinema ID (ex: "1806")
   - Format tehnic: `attrs` conține "imax", "4dx", "3d", "vip", etc.
   - Zi săptămână (marți = special)
   - Tip conținut (vezi Task 1.3)

3. Populează câmpurile `prices` și `box` pentru fiecare screening:
```python
{
  "prices": {"adult": "25-35", "student": "20-30"},
  "box": {}  # sau reduceri la casa de bilete dacă există
}
```

**Format afișare:** 
- Range fără unitate: `"25-35"` (sau `"25"` dacă `min == max`) — `docs/index.html` adaugă automat `" lei"` în funcția `price(s)`.
- Nu mai lăsa `prices: {}`

---

#### 1.3: Detecție conținut alternativ (filme-concert)

**Fișier modificat:** `cinemacity.py`

**Obiectiv:**
Identifică automat filmele-concert și evenimente speciale pentru a aplica prețul corect.

**Filme cunoscute cu conținut alternativ:**
- "BTS" (orice variantă)
- "Trooper: Rădăcini de dor"

**Cercetare necesară:**
1. În datele actuale (`docs/data/screenings.json`), caută aceste titluri
2. Verifică dacă au `attributeIds` special în API Cinema City
3. Verifică câmpul `presentationCode` sau alte metadate

**Implementare:**
- Dacă există flag API distinct → folosește-l
- Dacă nu → detecție pe baza titlului (regex pattern matching):
```python
ALTERNATIVE_CONTENT_PATTERNS = [
    r'\bBTS\b',
    r'Trooper.*R[ăa]d[ăa]cini',
    r'Concert',
    r'Live\s+Performance',
    # extinde pe baza cercetării
]
```

- Aplică prețul din `alternative_content` când se potrivește

---

#### 1.4: Script verificare actualizări PDF (opțional, nice-to-have)

**Fișier nou:** `check_cinemacity_pdf_updates.py`

**Funcționalitate:**
- Download PDF-uri Cinema City
- Calculează hash/checksum
- Compară cu hash salvat anterior
- Dacă diferă → log warning + salvează noul hash

**Rulare:**
- Manual când se suspectează schimbări
- Sau săptămânal prin GitHub Actions (bonus)

**Output:**
```
✓ AFI Cotroceni PDF - neschimbat
⚠ Mega Mall PDF - MODIFICAT! Re-rulează extract_cinemacity_prices.py
```

---

## TASK 2: Adăugare Cinema Europa

### Obiectiv
Adaugă Cinema Europa ca sursă nouă de scraping în proiect.

### Context
- **Site program:** https://cinemaeuropa.ro
- **Vânzare bilete:** https://m.iabilet.ro/bilete-cinema-europa-venue-5877/
- **Tip:** Cinema independent, 1 sală, fără tehnologii speciale (doar 2D)
- **Program:** Pun bilete și în săptămână, nu doar weekend
- **Orizont:** Variabil (1-3 luni în avans)

### Cerințe

#### 2.1: Cercetare structură site

**Obiectiv:** Înțelege cum e organizat programul și cum să-l extragi.

**Pași:**
1. Accesează https://cinemaeuropa.ro
2. Identifică:
   - Unde e programul (pagină specifică, calendar, listă)?
   -Structura HTML (clase CSS, ID-uri relevante)
   - Există link direct către pagina de bilete pentru fiecare film?
   - Sau trebuie să crawl-uim prin "weekend-uri tematice"?

3. Accesează https://m.iabilet.ro/bilete-cinema-europa-venue-5877/
4. Identifică:
   - Sunt evenimente listate direct sau prin categorii?
   - Weekend-urile tematice (ex: "Bring Your Friends") - au pattern predictibil?
   - E nevoie de crawling recursiv sau există un endpoint cu toate filmele?

**Output:**
Document tehnic (Markdown) cu:
- Structura HTML relevantă (cu exemple de clase/ID-uri)
- Flow-ul de navigare necesar
- Sample HTML (salvat ca `research_cinema_europa.html`)

---

#### 2.2: Implementare scraper Cinema Europa

**Fișier nou:** `cinema_europa.py`

**Funcție principală:** `scrape_cinema_europa()`

**Return:**
```python
(list_of_screenings, stats)
```

**Format screening:**
```python
{
    "id": "europa-YYYYMMDD-HHMM-slug",
    "cinema": "europa",
    "date": "YYYY-MM-DD",
    "time": "HH:MM",
    "title": "Titlul filmului",
    "age": None,  # sau "AG", "AP-12", etc. dacă există
    "note": None,  # sau notă eveniment (premieră, etc.)
    "audio": [],  # limbă audio (ex: ["RO"], ["EN"])
    "subs": [],   # subtitrări (ex: ["RO"])
    "dubbed": False,
    "tech": [],   # gol, Cinema Europa nu are tech specială
    "prices": {},  # de extras de pe iabilet
    "box": {},
    "status": "ok",
    "url": "link către pagina filmului sau bilete",
    "book": "link direct iabilet",
    "hall": None,
    "poster": None,  # dacă există în HTML
    "year": None,
    "runtime": None,
    "directors": []
}
```

**Strategie de scraping:**
1. **Opțiunea A (preferată):** Endpoint-ul JSON oficial `https://cinemaeuropa.ro/program.php`
   - Returnează toate evenimentele (`events`), inclusiv weekend-urile tematice cu `lineup` complet pe zile/ore/filme (`year, age`) și `prices` (`full`, `reduced`).
   - Pentru proiecțiile individuale unde `program.php` nu include `prices`, citește pagina de bilete `ev["url"]` (`https://bilete.cinemaeuropa.ro/.../`) și extrage tarifele din atributele `data-is-tariff="1"` (`data-tariff-name`, `data-tariff-sell-price`) și descrierea din JSON-LD.

2. **Opțiunea B (backup):** HTML/JSON-LD de pe `https://cinemaeuropa.ro/` sau `https://m.iabilet.ro/bilete-cinema-europa-venue-5877/`

**Implementare:**
- Folosește aceeași structură ca `cinemax.py` (`scrape_cinema_europa()` → `(list_of_screenings, stats)`)
- Nu folosi Selenium/browser automation și nici dependențe externe (doar stdlib: `urllib.request`, `json`, `re`, `html`) — workflow-ul `.github/workflows/scrape.yml` rulează fără `pip install`.

**Prețuri:**
- Extrage de pe iabilet (dacă sunt afișate)
- Sau lasă gol deocamdată (poate adăugăm mai târziu)

**Testare:**
- Trebuie să returneze cel puțin 10+ proiecții (dacă există în perioada curentă)
- Verifică că datele/orele sunt corecte (în viitor, nu în trecut)

---

#### 2.3: Integrare în scrape.py

**Fișier modificat:** `scrape.py`

**Adaugă:**
1. Import:
```python
import cinema_europa
```

2. În funcția `main()`, adaugă Cinema Europa la `cinemas` (similar cu `cinemax`) și apelează `process(...)`:
```python
cinemas["europa"] = {"name": "Cinema Europa", "short": "Europa", "color": "#a67c52", "tech": [], "kind": "independent"}
process("europa", "Cinema Europa", cinema_europa.scrape_cinema_europa, prev, today, now, all_items, sources)
```
(`process()` din `scrape.py` gestionează deja izolarea erorilor și păstrarea proiecțiilor viitoare ca `stale`.)

**Testare:**
- Rulează `python scrape.py` local
- Verifică că apar proiecții Europa în `docs/data/screenings.json`
- Verifică că apar pe site în filtrele "Cinema" și "Independente"

---

#### 2.4: Styling și culoare Cinema Europa

**Fișier verificat/modificat:** `docs/index.html`

**Verifică:**
- Culoarea `#a67c52` se vede bine în theme light și dark
- Cinema Europa apare dinamic în chip-urile de filtrare "Cinema" (construite din `D.cinemas`)
- Apare corect în filtrul "Tip" ca "Independente" (`kind: "independent"`)

**Nu modifica design-ul general** - doar asigură-te că totul funcționează.

---

## Medii de testare

### Setup local (Windows)
```bash
cd c:\Users\Doru\Desktop\clap-program-cinema
python scrape.py          # Test scraping
python tmdb.py           # Test identificare filme
# Verifică docs/data/screenings.json
# Deschide docs/index.html în browser
```

### Test GitHub Actions
1. Push modificări pe branch nou (ex: `feature/cinema-city-prices`)
2. Verifică workflow în `.github/workflows/scrape.yml`
3. Rulează manual din GitHub Actions tab
4. Verifică logs pentru erori

### Validare output
**Verificări pentru Cinema City:**
- [ ] Toate cinematografele (4) au prețuri în `screenings.json`
- [ ] Range-ul apare corect: `"prices": {"adult": "25-35"}` (fără `" lei"`, `docs/index.html` adaugă unitatea)
- [ ] Marțea are prețuri diferite (reduse)
- [ ] BTS/Trooper au prețuri "alternative content"

**Verificări pentru Cinema Europa:**
- [ ] Apar proiecții în `screenings.json` cu `"cinema": "europa"`
- [ ] Datele sunt în viitor (nu în trecut)
- [ ] Link-urile funcționează (du-te manual pe 2-3 să verifici)
- [ ] Apare în dropdown pe site

---

## Prioritizare

### HIGH Priority (must-have):
1. Task 1.1 - Extragere prețuri din PDF
2. Task 1.2 - Integrare prețuri în cinemacity.py
3. Task 2.1 - Cercetare Cinema Europa
4. Task 2.2 - Scraper Cinema Europa
5. Task 2.3 - Integrare Cinema Europa în scrape.py

### MEDIUM Priority (should-have):
6. Task 1.3 - Detecție conținut alternativ
7. Task 2.4 - Styling Cinema Europa

### LOW Priority (nice-to-have):
8. Task 1.4 - Script verificare PDF updates

---

## Note pentru AI executor

### Ce să NU faci:
- ❌ Nu folosi Selenium, Puppeteer sau browser automation
- ❌ Nu schimba design-ul site-ului (doar adaugă funcționalitate)
- ❌ Nu modifica structura JSON existentă (menține compatibilitate)
- ❌ Nu șterge cod existent fără aprobare

### Ce să faci:
- ✅ Întreabă înainte să faci asumpții majore
- ✅ Testează local înainte să declari task-ul gata
- ✅ Documentează cod nou (comentarii în limba engleză)
- ✅ Păstrează stilul de cod existent (vezi `cinemax.py` ca exemplu)
- ✅ Returnează erori clare, nu fail silent

### Workflow Git:
1. Lucru local pe branch-ul curent sau branch dedicat; commit incremental la cerere
2. Nu face `push` automat fără confirmarea utilizatorului
3. Anunță când e gata pentru review

### Comunicare:
- Raportează progres: "Task 1.1: 60% - am extras tabelul principal, lipsește parsarea marți"
- Întreabă când blochezi: "Task 2.1: iabilet folosește JavaScript dinamic, nu pot scrape HTML static. Alternative?"
- Propune soluții: "Am găsit 2 variante pentru X, recomand varianta A pentru că..."

---

## Resurse utile

### Fișiere relevante existente:
- `scrape.py` - orchestrator scraping, vezi cum e integrat Eventbook
- `cinemax.py` - exemplu bun de scraper independent
- `cinemacity.py` - aici adaugi prețurile
- `tmdb.py` - identificare filme (nu e nevoie modificat)
- `docs/index.html` - frontend (minim modificări)

### Biblioteci Python folosite:
- `urllib.request` - HTTP requests
- `json` - JSON parsing
- `re` - regex
- `datetime` - date/time handling
- **Poți adăuga:** `pdfplumber` sau `PyPDF2` pentru PDF-uri

### Testing:
```bash
# Test rapid un scraper
python -c "import cinema_europa; print(cinema_europa.scrape_cinema_europa())"

# Verifică JSON valid
python -c "import json; json.load(open('docs/data/screenings.json'))"
```

---

**Ultima actualizare:** 2026-12-11
**Creat de:** Arhitect (Kiro AI)
**Pentru:** Executor AI (de specificat)
