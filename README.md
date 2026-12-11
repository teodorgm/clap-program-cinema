# CLAP — Cinema Local, Arhive și Proiecții

Aplicație web statică și pipeline automat de colectare a programului de cinema din București. Proiectul agregă proiecțiile din mai multe surse, le îmbogățește cu metadate despre filme, clasificări de vârstă și dimensiuni ale sălilor, apoi publică rezultatul într-o interfață statică în limba română (`docs/index.html`).

---

## Cum funcționează

Fluxul principal este rulat automat prin GitHub Actions (de 5 ori pe zi, la minutul `:17` al orelor `05, 09, 13, 17, 21` UTC, sau manual):

1. **Colectarea programului (`scrape.py`)**
   * **Săli independente prin Eventbook:** Elvire Popesco, Union, Apollo111, Eforie și Muzeul Țăranului (Studio Horia Bernea), inclusiv reguli pentru reduceri la casa de bilete (`BOX_RULES`).
   * **Cinema City București (`cinemacity.py`):** citește API-ul public JSON (`quickbook/10107`) pentru locațiile din București (`AFI`, `Mega Mall`, `Park Lake`, `Sun Plaza` și altele descoperite dinamic), pe un orizont de 14 zile.
   * **Cine-max Veranda (`cinemax.py`):** interoghează endpoint-ul `/main-ajax` (POST) și calculează tarifele orientative pe zile ale săptămânii, sărbători legale fixe și formate (`VIP`, `UltraX`).
   * **Reziliență:** fiecare sursă este procesată separat; dacă o sursă eșuează, se păstrează proiecțiile viitoare anterioare marcate ca `stale`.
   * **Ieșire:** scrie `docs/data/screenings.json`.

2. **Gruparea filmelor și îmbogățirea datelor (`tmdb.py`, `cnc.py`, `sali.py`, `overrides.json`)**
   * Comasează variantele aceluiași titlu/film și aplică excepții sau marcaje manuale din `overrides.json` (inclusiv intrări non-film sau forțare `kids`).
   * Face cross-check cu registrul CNC (`cnc.py`, așteptând fișierele locale `registru/filme.html` și `registru/arta.html`) pentru titluri originale/alternative, an, durată și clasificare de vârstă (`AG`, `AP-12`, `N-15`, `IM-18`).
   * Interoghează **TMDB API** (când este setat `TMDB_TOKEN`) pentru detalii, postere, regie, distribuție și sinopsis, păstrând cache-ul în `docs/data/tmdb_cache.json`.
   * Extrage notele **IMDb** din dataset-ul public `title.ratings.tsv.gz` și, opțional (`LETTERBOXD=1`), notele **Letterboxd**.
   * Adaugă dimensiunea ecranului (`sz` de la `1` la `4` și `szt`) pe baza registrului sălilor CNC (`sali.py`, din `registru/sali.html`).

3. **Interfața web (`docs/index.html`)**
   * Pagină statică în română cu suport pentru temă luminoasă/întunecată (`prefers-color-scheme` și `data-theme`).
   * Filtrare după tipul cinematografului (`Toate`, `Independente`, `Multiplex`), cinema, săptămână și zi, categorie de preț (`Adult`, `Elev / student`, `Pensionar`), ascundere `sold out`, ascundere filme marcate ca văzute (salvate local în `localStorage` prin apăsare lungă pe card), filtre suplimentare pentru note minime IMDb/Letterboxd și ascundere filme pentru copii, plus căutare instantanee după titlu sau regizor.

---

## Structura proiectului

```text
.
├── .github/workflows/
│   ├── probe_cnc.yml      # Workflow manual (workflow_dispatch) pentru testare CNC
│   ├── probe_hall.yml     # Workflow manual (workflow_dispatch) pentru testare săli Cine-max
│   └── scrape.yml         # Workflow programat + manual: scrape.py -> tmdb.py -> commit docs/data
├── docs/
│   ├── index.html         # Interfața web statică (CLAP)
│   └── data/
│       └── hall_probe.txt # Rezultatul ultimului test de investigare a paginii de bilete Cine-max
├── cinemacity.py          # Scraper pentru API-ul Cinema City România (București)
├── cinemax.py             # Scraper pentru Cine-max Veranda (/main-ajax)
├── cnc.py                 # Parsare și potrivire cu registrul CNC (registru/filme.html, registru/arta.html)
├── overrides.json         # Mapări manuale către ID-uri TMDB sau marcaje non-film ("n")
├── probe_hall.py          # Script de diagnostic pentru structura paginilor/JS de la tickets.cine-max.ro
├── sali.py                # Potrivirea proiecțiilor cu dimensiunile sălilor din registru/sali.html
├── scrape.py              # Orchestratorul principal de scraping (Eventbook + Cinema City + Cine-max)
└── tmdb.py                # Gruparea titlurilor, cross-check CNC, îmbogățire TMDB, IMDb și Letterboxd
