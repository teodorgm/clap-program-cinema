# Research: Cinema Europa (`cinemaeuropa.ro` / `bilete.cinemaeuropa.ro`)

## Overview
Cinema Europa (Calea Moșilor 127, București) publishes its live schedule via a dedicated JSON endpoint used by `https://cinemaeuropa.ro/` and `https://cinemaeuropa.ro/calendar.html`:

- **Primary JSON feed:** `https://cinemaeuropa.ro/program.php`
- **Fallback HTML/JSON-LD:** `https://cinemaeuropa.ro/` (`<script type="application/ld+json">` `@graph` of `ScreeningEvent` items)
- **Ticketing portal (white-label iaBilet):** `https://bilete.cinemaeuropa.ro/.../` (mirrored on `https://m.iabilet.ro/bilete-cinema-europa-venue-5877/`)

## Structure of `https://cinemaeuropa.ro/program.php`
Returns `{ "ok": true, "events": [...] }`.

1. **Multi-day / thematic weekend events** (`"multi_day": true`, `"lineup": [...]`):
   - `title`: Weekend theme name (e.g., `"Bring your bestie weekend"`)
   - `url`: Ticket link on `bilete.cinemaeuropa.ro`
   - `lineup`: List of day blocks (`{"date": "YYYY-MM-DD", "films": [...]}`):
     - `time`: `"HH:MM"`
     - `film`: Film title
     - `info`: Optional `"YYYY, 12+"` (year + age rating)
     - `sold_out`: boolean
     - `url`: optional per-film ticket link
   - `prices`: `{"full": 30, "reduced": 20, "reduced_for": "Elevi, studenti, pensionari", "pass_full": 120, ...}`
   - `grup`: truthy on synthetic summary cards (skip when scraping individual screenings)

2. **Single-screening events** (`"multi_day": false`, no `lineup`):
   - `id`, `title` (often prefixed with `"Avanpremieră "` and/or suffixed with `" - 15 Decembrie"`), `url`, `start` (`"YYYY-MM-DD"`), `time` (`"HH:MM"`), `tickets`, `sold_out`, `poster`, `image`, `tags`, `note` (`{"ro": "...", "en": "..."}`).
   - `prices` is omitted from `program.php` for single screenings, so ticket prices and description are read from the `bilete.cinemaeuropa.ro` event page (`ev["url"]`).

## Ticket Page HTML Structure (`https://bilete.cinemaeuropa.ro/.../`)
Server-rendered HTML (no JS/Selenium needed):
- **Tariffs container:** `<div data-is-tariffs-container="1">`
  - Each tariff row: `<div data-is-tariff="1" data-tariff-id="..." data-tariff-name="..." data-tariff-sell-price="45" data-tariff-sell-currency="RON" ...>`
  - Examples observed:
    - `Acces General` → `adult`
    - `Acces General - Elev, Student, Pensionar` / `Acces General - Redus (Elev, Student, Pensionar)` → `student`, `pensioner`
- **Description:** `<script type="application/ld+json">` `"@type": "Event"` → `"description"` field.

## Navigation / Scraping Flow
1. `GET https://cinemaeuropa.ro/program.php` (fallback: parse `ScreeningEvent` JSON-LD from `https://cinemaeuropa.ro/`).
2. Skip synthetic `grup` entries and screenings with `date < today_ro` (`Europe/Bucharest`).
3. Expand `lineup` entries into individual film screenings; parse `year` and `age` from `info`, and `prices` from `ev["prices"]`.
4. For single-screening events, clean `"Avanpremieră ... - DD Lună"` titles into `title` + `note`, and fetch each unique `ev["url"]` once to extract `prices` from `data-is-tariff="1"` attributes and `desc` from JSON-LD.
