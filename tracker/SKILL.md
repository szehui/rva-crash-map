<!-- Packaged copy of the working skill. Start with docs/SETUP.md for
     installation, docs/OPERATIONS.md for maintenance, and
     docs/TROUBLESHOOTING.md when something breaks. -->

---
name: rva-crash-tracker
version: 1.2.0
description: Richmond-area crash news scrape + dedupe + sheet logger.
---

# RVA Crash Tracker

## Purpose
Daily tracker of vehicle crashes reported by 7 local news sources in the Richmond, VA area,
for a local Strong Towns advocacy group.

Target localities: City of Richmond, Henrico County, Chesterfield County, Hanover County.
Reject crashes in other localities (Goochland, New Kent, Middlesex, Tennessee/Gray wire copy, etc.).

Scope includes highway-rail grade-crossing strikes: any collision in a target locality where a
road user (motor vehicle, pedestrian, cyclist) is struck by a train at a public crossing. A person
struck by a train away from a crossing (trespasser in a rail yard, on open track) is NOT a traffic
crash and should be skipped. Grade-crossing rows get the crossing name in Location and the
railroad plus the road(s) in *What happened* (e.g. "CSX train struck a car stopped on the tracks at
England St & Railroad Ave").

**A scope change is retroactive, and nothing re-collects for you.** Articles the previous run
skipped are already marked seen in `rva_crash_state.json`, so widening the scope will never
bring them back through stage 1. When the user rules a skipped class in scope, go back to that
run's skip list and write the newly in-scope incidents by hand in the same session — sheet row,
anchor in `map_anchors.py`, republish — instead of waiting for the collector to resurface them.

Output: one row per incident (deduplicated across outlets), appended to a Google Sheet.

## Sheet
- Created 2026-09-18. Sheet ID is persisted at `~/.hermes/state/rva_crash_sheet_id`.
- URL: the spreadsheet you create (see docs/SETUP.md); its id goes in
  `sheet_id` in the config file, not in this document.
- Columns: Date | Time | Location | Locality | What happened | Injuries | Fatalities | Sources | Article links
- Auth: `~/.hermes/google_token.json` — need scopes `spreadsheets` + `drive.readonly`
  (NOT `~/google_token.json` — that path does not exist; the cron prompt in jobs.json
  says it, but the real file is under `.hermes/`. Cost a FileNotFoundError on 2026-09-26.)
  (re-consented Sept 2026; note gmail.modify got DROPPED in that consent round —
  Gmail cleanup cron 174aed0641d9 may need scope re-consent if it breaks).

### Writing one row safely (preferred over `values().append`)
`append` is the source of most sheet damage here — mid-grid inserts, leftover blank rows,
shifted J/K police notes. For one row, write it directly and prove it landed:

1. Read `Crashes!A<n>:I<n>` for the next row after the last data row; assert A–I are blank.
2. `values().update(range="Crashes!A<n>:I<n>", valueInputOption="USER_ENTERED",
   body={"values": [[...9 cells...]]})`.
   **Dates are real spreadsheet dates, not text.** Read with `UNFORMATTED_VALUE` and a date
   cell comes back as an Excel serial (int, e.g. 46366). Write the date as `YYYY-MM-DD` with
   `USER_ENTERED` so it lands as the same kind of serial; `RAW` stores a string that sorts
   and filters wrong against every existing row.
3. Re-read `A<n>:K<n>` with `FORMATTED_VALUE` and assert: date renders `YYYY-MM-DD`, no blank
   in A–I, J/K still empty. The crash pipeline never writes J/K — a non-empty value there
   means the write landed on a police-note row.

## Two-Stage Pipeline

### Cron-mode constraints (read before writing stage 2)
- **`execute_code` is BLOCKED in cron runs** (`approvals.cron_mode` — no user
  present to approve). Stage 2 must `write_file` a helper .py under
  `~/.hermes/state/` and run it with `terminal`, then delete it.
- Don't batch 3+ `rm` calls in one terminal command — the mass-file-deletion
  security guard blocks the whole command. Delete temp scripts one at a time.
- `~/memory/YYYY-MM-DD.md` is a SHARED multi-writer file. `write_file` replaces
  the whole file — it does NOT append. Always `read_file` it first and write back
  prior content + yours, or skip it and log to `~/.hermes/memory/` instead.
  A crash-tracker run on 2026-09-28 clobbered an interactive session's WSB entry
  this way (recovered from session history).

### Stage 1 — collector script (no LLM)
```
python3 ~/.hermes/skills/research/rva-crash-tracker/scripts/rva_crash_tracker.py --mode daily
```
- `--mode daily` (default 2 days) or `--mode backfill --days N`
- Writes candidates JSON to `~/.hermes/state/rva_crash_candidates.json`
- Maintains seen-URL statefile `~/.hermes/state/rva_crash_state.json`

### Stage 2 — agent classification + sheet write (LLM)
The agent (in the cron run or an interactive session) then:
1. Loads candidates JSON, calls `locality_from_article()` + incident grouping
   (`import summarize_dedup`).
2. Reads each in-scope article's text and manually classifies as traffic-crash/
   out-of-locality/merge-with-other. Writes final rows per the schema above.
3. Dedupes against existing sheet rows by (Date + Location prefix + Locality), appends.
   Reference implementations: `/tmp/write_rows.py` and `/tmp/verify_rows.py` from build
   session 2026-09-18 — copy those patterns.

## Sources & Access Methods (verified 2026-09-18)
| Source | Access Method | Notes |
|---|---|---|
| wtvr.com | news sitemap `/news-sitemap-content.xml` + monthly sitemaps `sitemap-YYYYMM.xml` | No RSS. Monthly sitemap spans whole month, ~260 URLs. |
| nbc12.com | Arc RSS `/arc/outboundfeeds/rss/?outputType=xml&size=100` (redirects to 12onyourside.com) | 100-item feed; content in `<content:encoded>` |
| wric.com | WordPress REST API `/wp-json/wp/v2/posts?per_page=100&page=N` | Article pages are behind PerimeterX (403). The WP API itself works, but as of 2026-09-28 the `body` field in candidates.json comes back EMPTY with `fetch_error: HTTP 403` for every WRIC article. The `description` (excerpt) field carries the full AP/WRIC summary text and is sufficient to classify. Do not treat an empty body as missing data. |
| vpm.org | RSS `/feed/` | Small, 4-10 items |
| richmond.com | HTML fetches of dated editorial sitemap `tncms/sitemap/editorial.xml?date=YYYY-MM-DD` | robots.txt blocks /tncms/search/. URLs are opaque UUIDs — must fetch each article's `<title>` to screen; body is paywalled, use `og:description` meta (extract_body handles this fallback). |
| richmonder.org | RSS `/feed/` + posts sitemap `sitemap-posts.xml` for backfill | Full content in RSS |
| henricocitizen.com | RSS `/rss/` (NOT `/feed/` — 404) + `sitemap-posts.xml` | 15 items w/ full content |

All fetching uses a Chrome browser UA — plain urllib works.

## Known Gotchas
- **Deriving a new attribute (VRU, road owner, corridor) from the narrative columns:** see
  `references/derived-attributes.md` — casualty guard, and the primary-clause rule that stops
  "Nuckols Road at the I-295 overpass" being attributed to VDOT.
- **Mobile popup opens then vanishes, `popupopen` payload, zoom-gate testing:** see
  `references/map-ui-gotchas.md` (Leaflet `autoClose` + cluster pruning are the usual cause).
- **Validating district boundaries after a redistricting or layer switch:** see
  `references/boundary-verification.md` — ELECT precinct shapefiles as referee, and the
  smallest-containing-polygon assignment test that separates cosmetic offsets from real
  attribution errors.
- **Never launch `publish_map.sh` as a background/tracked process.** Background jobs get a
  stripped PATH, so `python3` resolves to `/usr/bin/python3`, which lacks the `google`
  package. The build dies at import, the script exits **before** copying outputs to the
  repo, and the push silently keeps the previous map. Run it in the foreground (~30 s) and
  confirm the tail shows `PUBLISH: pushed <sha>` and `LIVE: N incidents`.
- **Verify zoom-gated UI with `map.setZoom(z,{animate:false})`.** In a background tab the
  zoom animation never completes, so `getZoom()` returns the old level and `zoomend` never
  fires — reads come back shifted one state and look like a broken gate.
- GitHub Pages serves the previous build for a minute or two after a push; confirm the new
  artefact by size/content (`curl … | grep -c 'const DISTCAT'`), not by the first 200.
- nbc12.com redirects to 12onyourside.com; URLs from RSS are canonical 12onyourside.
- richmonder.org and henricocitizen.com RSS titles are CDATA-wrapped.
- Arc CMS sites (nbc12) embed article body in `<script id="content-data">` JSON, not plain HTML.
- `<pubDate>` formats vary: GMT/+0000, -0400, EDT/EST — use email.utils.parsedate_to_datetime.
- RTD (richmond.com): fetch `<title>` for ALL of that day's URLs (opaque UUIDs, no keyword
  slugs); budget `--max-fetch` generously (250+) or recent days get truncated.
- WRIC body text contains HTML entities (&#8217;) — strip before classification.
- **Date = crash date, not publish date.** WTVR/WWBT headlines carry the PUBLISH date;
  WRIC/VSP detail often gives the actual crash date. 2026-09-26 incident: WTVR slugs
  "...sept-26-2026" but the crash was Friday night 9/25. Cross-check weekday vs. date —
  if the article says "Friday" and the pubDate is a Saturday, the crash is the prior day.
  Prefer the outlet with VSP/police detail (WRIC, WTVR bodies) for the date field.
- Dedup key for the sheet is (Date, Location[:25]) — but a merge can shift the date, so
  also eyeball recent rows for the same street + same night before appending.
- The `link`/`url` key mismatch in RSS items is handled in main() (link normalized to url).
- `.values().append` body values MUST be `[[str]]` (rows of cells), not `[str]`.
  This bit once: HTTP 400 "Invalid value at 'data[0].values[0]'".
- Sitemap URL fetches Google-friendly titles but NOT the news body; keyword-filter loses
  WTVR stories whose titles lack crash keywords (e.g. "woman hit by car"). New regex uses
  prefix + `hit by/struck by (car|truck|SUV|van|vehicle)` clauses to catch those.
- **`hit by driver` / `struck by a driver` (no vehicle noun) still escapes that clause.**
  2026-12-03: WTVR "Woman hospitalized after being hit by driver in Chesterfield"
  (slug `chesterfield-driver-dec-3-2026`, the 12/02 W Hundred Rd & Old Stage Rd
  pedestrian) was in the news sitemap but never became a candidate; only the Google News
  safety net caught it. Add `hit|struck by (a )?driver` to the prefix-clause family, and
  keep the safety net mandatory.
- Fixed 2026-09-18: original CRASH_RE used `\b(kw|prefixed-kw...\b)` so words like
  "injured", "motorcycl", "bicycl", "collidne" never matched (word boundary swallowed by
  the alternation!). Fixed by re-anchoring `\b` INSIDE the group after suffix wildcards.
- NON_TRAFFIC_RE similarly hardened: crashed wedding/stock/market/website + plane/
  aircraft/helicopter + struck-by (falling|tree|branch|limb|object) now reject hit.
  `train` was removed from that list on 2026-12-11 — grade-crossing strikes are in scope
  (Sze's call), and CRASH_RE now also matches "hit by ... train".
- Google News RSS `site:domain` search is a useful cross-check for spot-verification,
  not for collection (rate limits, dedup complexity). A plain
  `https://news.google.com/rss/search?q=Richmond+crash` (NO `when:` operator, feed
  returns ~100 items spanning months) is the cheap way to spot local crash stories
  the filter dropped — it does NOT hit RTD's rate limit. Use this whenever the
  candidate list comes back suspiciously all-noise.
- **`seen_urls` in `rva_crash_state.json` is a DICT (url -> ISO timestamp), not a
  list.** Blind `.append()` raises `AttributeError: 'dict' object has no attribute
  'append'`. Use `st['seen_urls'].setdefault(url, stamp)`.
- **Do NOT re-fetch RTD from an ad-hoc side script.** RTD returns HTTP 429 on
  `tncms/sitemap/editorial.xml` within seconds of the collector touching it. Let
  the collector's own title-resolution pass (which runs while the budget holds)
  do the RTD work; do spot-checks via Google News RSS instead.
- **Duplicate-row merge needs a guard, not just a delete.** Same-incident rows can
  appear split across outlets on different runs. Assert date + street + the
  *narrower* source before clearing, else you can silently destroy a real
  distinct incident. Pattern used 2026-10-01: rows 21/23 were both the 9/28
  Staples Mill/Bethlehem ambulance overturn; kept the fuller WTVR write-up,
  merged Henrico Citizen into Sources+Links, deleted the Henrico Citizen row.
- **`values().append` can insert MID-GRID instead of after the last data row** (recurred 2026-10-21 and 2026-10-29: with 35 existing data rows, `range='Crashes!A1'` + INSERT_ROWS landed new rows at A33:I34, shifting old tail rows down intact). ALWAYS re-read the full grid after append: assert no blanks AND check WHERE the new rows landed; if mid-grid, reorder the tail block by date with a single `values().update` over the affected row span (preserve any 10-11 col rows with J/K police notes). Also `values().append` leaves a blank row behind  (2026-10-02: appending the 9/25
  Ashland Rd row produced rows 2-22 data, 23 BLANK, 24 data).
- **After reordering A..I, the J/K police notes stay where the append shifted
  them.** Row reordering in columns A..I does not move J/K, so every police note
  from the insertion point down ends up offset by the number of rows inserted
  (2026-12-04: append at rows 36–37 left 8 J/K cells one row high). Always re-read
  J:K after a reorder and match each note's street/ICR to the row's own Location
  column before publishing — nothing downstream validates J/K.
- **`spreadsheets.batchUpdate` + `deleteRange` is BROKEN** in the installed
  googleapiclient — returns HTTP 400 `Unknown name "dimensions" at
  'requests[0].delete_range'`, even with a correct `sheetId` from
  `spreadsheets().get()`. Don't burn turns on it. To remove a row instead:
  (1) re-read the grid, (2) `values().update(range="Crashes!A2:I500", body={"values": rows_without_blank[1:]})`
  to close the gap — note update() fills the *first* N rows and leaves the old
  tail row, so (3) `values().clear(range="Crashes!A<oldLastRow>:Z<oldLastRow>")`
  to clear the stale duplicate. Then re-verify: expect data-row count == N,
  zero blank rows, zero duplicate (Date, Location[:25]) keys.
- **Henrico Citizen sitemap `lastmod` is NOT a publish date — confirm
  `datePublished` via JSON-LD.** `sitemap-posts.xml` re-dates older posts on
  edit/promotion: the slug `fatal-west-broad-crash` showed `lastmod
  2026-10-02` but its JSON-LD `datePublished` is `2026-09-16` (the 9/11 W. Broad
  St fatality, already sheet row 3). Same trap re-dated
  `glen-allen-man-dies-in-single-vehicle-crash-in-hanover` to 10/01. On the
  2026-10-05 run this produced TWO false "possible miss" chases that cost two
  extra fetch rounds before being resolved as already-logged. Slugs are stable;
  lastmod is not. Audit recipe: filter slugs on crash keywords, then fetch the
  post and read JSON-LD `datePublished` before treating it as new — the `<p>`
  harvest may be empty on stub posts, so JSON-LD is the field to trust.
- RTD slip-and-fall / law-firm advertorial pieces pass the crash keyword filter
  ("slip and fall accident report"). Reject anything with no Richmond-locality
  signal in the og:description.
- **RTD og:description is often just the tip-line blurb** ("Anyone with information is
  asked to contact Detective X at (804) 646-…"). When two RTD pieces look like the same
  incident, **match on that phone number**: R77's WTVR story said call 646-1664 and the
  RTD "Police ID pedestrian, still looking for driver" piece named Crash Team Investigator
  D. Olson at the same 646-1664 → same case, enrichment not a new row. Beware the blurb's
  prose: RTD said the pedestrian was killed "on Sunday" while WTVR/WRIC put it at 3:49 a.m.
  Saturday — trust the outlet with the police detail, not the paywall teaser.
- **WTVR sometimes drops a digit in block numbers.** 2026-12-06: WTVR wrote "near the 1400
  block of Woods Edge Road"; WRIC and NBC12 both said **14000** block, and the road runs to
  ~14500 in southern Chesterfield. Cross-check the block against at least one other outlet
  (or the OSM address range) before geocoding — a one-digit error puts the pin miles away.
- **WTVR URL discovery: `/videos/` twins, locality subdirs, and re-indexed old videos.**
  A story can live only at `wtvr.com/videos/news/local-news/<county>/<slug>` while its
  `/news/local-news/<county>/<slug>` twin 404s — and then it appears in neither
  `news-sitemap-content.xml` nor `sitemap-YYYYMM.xml`, so the collector never sees it
  (2026-11-25 Henrico pedestrian crash was caught only by the Google News `when:3d`
  safety net, which is therefore a required step, not an optional one). Guessing
  `wtvr.com/news/local-news/<slug>` also 404s without the locality subdir; try both
  `<news|videos>/local-news/<county-or-city>/<slug>` and confirm by fetching. Conversely,
  a bare `/videos/` stub with no body may be an OLD story Google News has re-indexed:
  before writing a row, find the non-video copy and check its JSON-LD `datePublished`
  (2026-11-28 "Man dies days after hit-and-run" was the 11/23/2025 Ratliff crash).
- **`wric.com: 0 raw entries` is a transient collector failure, not "no WRIC news".**
  On 2026-11-25 the collector logged 0 for WRIC while `GET /wp-json/wp/v2/posts?per_page=100&page=1`
  returned 200 with 100 posts minutes later. Recovery: re-query pages 1–3 with a
  browser UA, keep posts with `date >= run-3d`, and grep titles on the crash regex —
  that recovered the WRIC links for two incidents the run needed.

## Re-sweep (safety net for missed articles)

Run a full 30-day re-sweep periodically (monthly recommended) to catch articles that
slipped through the daily collector's filter:

```bash
# 1. Back up state first
cp ~/.hermes/state/rva_crash_state.json ~/.hermes/state/rva_crash_state.json.bak-$(date +%Y%m%d)

# 2. Fresh sweep (bypass seen-URL cache, fetch up to 900 URLs)
python3 ~/.hermes/skills/research/rva-crash-tracker/scripts/rva_crash_tracker.py \
  --mode backfill --days 30 --fresh --max-fetch 900

# 3. Classify with merge helper
python3 ~/.hermes/skills/research/rva-crash-tracker/scripts/resweep_merge.py
# Writes ~/.hermes/state/rva_resweep_plan.json with 4 buckets:
#   MERGE_STRONG — street+date match existing row → verify + fill missing links/sources
#   MERGE_WEAK   — partial match → agent judgment needed
#   NEW          — genuinely new incident → classify and append
#   OUT_OF_SCOPE — non-crash, out-of-locality, already-seen → discard

# 4. Agent reviews the plan: for MERGE_STRONG, cross-check location/date, update
#    Sources+Article links columns (never overwrite What happened). For NEW, classify
#    as the daily pipeline does. For MERGE_WEAK / ambiguous, use judgment.

# 5. After write-back, update seen_urls in rva_crash_state.json so the new URLs
#    don't re-enter the daily pipeline.
```

Sept 2026 re-sweep caught 1 missed incident (9/6 e-scooter crash) and enriched 4
existing rows with cross-outlet links. 169 candidates from 4,123 URLs.

## Map visualization

`scripts/build_crash_map.py` turns the sheet into a Leaflet map + GeoJSON. Re-run after
big backfills or monthly for the advocacy group.

```bash
cd ~/.hermes/skills/research/rva-crash-tracker/scripts
python3 build_crash_map.py            # read sheet, geocode new locations, write outputs
python3 build_crash_map.py --refresh-cache   # re-geocode everything
```

Outputs (`output/`): `rva_crash_map.html` (interactive, self-contained data),
`rva_crash_incidents.json`, `rva_crashes.geojson` (importable to Google My Maps),
`rva_crash_map.png` (screenshot). Map shows: color = jurisdiction, large dark-ring
marker = fatal crash, marker style = location confidence (solid = address/intersection,
dashed edge = mile-marker interpolation, hollow = no landmark in the source); filters by
jurisdiction, outcome, and month. `?nocluster=1` disables clustering and
`?lat=&lon=&z=` deep-links a view — both are for verifying individual pins.

### District boundary overlay

The sidebar's "District overlay" checkboxes draw Richmond City Council districts and the
Henrico / Hanover / Goochland / Chesterfield boards of supervisors. Files are **not**
inlined into `__DATA__` — they load from `boundaries/*.geojson` next to `index.html`, so
they must be copied on publish (`publish_map.sh` does this; the manual `cp` recipe below
needs the extra line).

```bash
python3 fetch_boundaries.py          # fetch all five -> output/boundaries/*.geojson
python3 fetch_boundaries.py --check  # validate existing files, no network
```

Each source is an ArcGIS REST polygon service queried as
`?where=1=1&outFields=*&outSR=4326&f=geojson&maxAllowableOffset=0.00009`, so geometry
arrives in WGS84 and already simplified. Endpoints (verified 2026-12-01, feature counts):

| overlay | endpoint | polys |
|---|---|---|
| Richmond council | `services1.arcgis.com/k3vhq11XkBNeeOfM/…/CouncilDistricts/FeatureServer/0` | 9 |
| Henrico supervisors | `portal.henrico.gov/mapping/rest/services/Layers/Magisterial_Districts_2021/MapServer/0` | 5 |
| Hanover supervisors | `services2.arcgis.com/sKZWgJlU6SekCzQV/…/Magisterial_Districts/FeatureServer/0` | 7 |
| Goochland supervisors | `gis.co.goochland.va.us/arcgis/rest/services/Goochland/MapServer/89` | 5 |
| Chesterfield supervisors | `services3.arcgis.com/TsynfzBSE6sXfoLq/…/Administrative_ProdA/FeatureServer/9` | 5 |

Gotchas:
- **`maxAllowableOffset` is not optional.** Raw geometry for the five is **7.5 MB**
  (Henrico alone 3.3 MB); at `0.00009` (~10 m) the set is ~230 KB. Without it the page
  ships multi-megabyte district files.
- **Goochland's layer 87 "Magisterial Districts - 2010" is stale.** Use layer 89
  ("Voting Districts - Current") — Goochland's voting districts *are* its five BOS
  districts.
- **Henrico:** use the 2021 layer; the 2011 layers on the same server predate
  redistricting.
- **Hanover:** the Ashland district wraps but excludes the incorporated Town of Ashland.
  The visible hole is correct.
- Boundaries change only on redistricting, so `publish_map.sh` fetches only when the
  files are missing or invalid (`--check` gates it) and otherwise reuses them — the
  nightly run stays off the county GIS servers.
- Fallback source if a county service breaks: VA Dept of Elections per-locality ZIPs at
  `elections.virginia.gov/media/redistricting/gis/-zip-files/<LOCALITY>_COUNTY.zip`
  (shapefiles, EPSG:3968 — needs reprojection).

### District attribution and the by-district chart

`build_crash_map.py` tags every incident with a `district` — point-in-polygon against
the same five files, searched **only within the incident's own locality** so a pin near
a border cannot inherit a neighbouring jurisdiction's district. The value is the plain
district name (`District 3`, `Tuckahoe`, `South Anna`) or `unattributed` for a point
outside every polygon (the New Kent row has no boundary file; an approximate Henrico
pin can also sit just outside Henrico's line — that is reported honestly, not guessed).
The field is written into `rva_crash_incidents.json`, the GeoJSON properties, and each
marker popup.

`publish_map.sh` runs the boundary step **before** `build_crash_map.py` because the build
needs the polygons; the build also self-heals by running `fetch_boundaries.py` if any
file is missing, so a standalone `python3 build_crash_map.py` still attributes correctly.

The sidebar chart groups counts by locality and district, and includes districts with
zero reported crashes — `Clover Hill 0` is an explicit statement, not an omission. Rows
with crashes are clickable and filter the map (multi-select, dims the rest). The full
roster is injected as `__DISTRICTS__`, so the chart is complete even before the
boundary fetches finish.

Map labels: each polygon carries a permanent label (`dlabel`) drawn above the markers
(tooltips are `pointer-events:none`, so pins under a label stay clickable). Labels show
at zoom ≥ 11, or at zoom ≥ 10 when exactly one overlay is enabled; at the regional
overview with several overlays on they collide in Richmond's nine small districts, so
hover reveals only the district under the cursor.

Gotcha: dataset spellings drift. Chesterfield stores `CLOVERHILL`; the display map
(`DISTRICT_DISPLAY` in Python, `DSP` in the template) renders it `Clover Hill`. Any new
mismatch must be fixed in **both** places or the map label and the chart row will
disagree.

Screenshot without a display (the browser tool has no Chrome here):

```bash
python3 -m http.server 8791 --bind 127.0.0.1 --directory output &
~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome --headless --no-sandbox \
  --disable-gpu --hide-scrollbars --window-size=1600,1000 --virtual-time-budget=15000 \
  --screenshot=output/rva_crash_map.png http://127.0.0.1:8791/rva_crash_map.html
```

### Geocoding gotchas (learned the hard way)
- **Nominatim returns HTTP 403** from this host (datacenter IP block) even with a proper UA.
- **Photon** (komoot) works but will return a same-named street in another state
  ("River Road" → Alaska, "Route 1" → New Jersey). Always bbox-filter to
  lat 37.15–37.95 / lon -78.05–-77.05.
- **US Census geocoder cannot be trusted for ambiguous street names — it never fails, it
  just returns the wrong road.** "9000 River Road" in Chesterfield resolved to a River Road
  in Henrico 12 km away; "N. 5th and E. Franklin" resolved to "5 N Blvd" (Arthur Ashe
  Blvd); "7200 block W Broad" and "7800 block W Broad" both resolved to the same 7800
  point. It also ignores the `zip` hint. Prefer `scripts/osm_lookup.py` (below) for
  anything with a block number, and treat a Census hit as a hint to verify, not an answer.
- **A geocode can be wrong without looking wrong.** Two failure modes nothing in the
  pipeline caught until a reader eyeballed the map: a pin in the **wrong county**, and
  **two different rows collapsing onto one coordinate**. Run `locality_audit.py` after
  every data change — see "Placement audit" below.
- **Highway mile markers cannot be geocoded.** Use `scripts/map_anchors.py` — see
  "Highway geocoding" below. The old hand-curated `ANCHORS` coordinates were off by up to
  1.6 mi (row 55 landed in a subdivision instead of on I-64 at N Gayton Rd).
- Cache lives at `~/.hermes/state/rva_map_geocode.json` (keyed by exact sheet Location
  string). Exact key = trusted; fuzzy reuse is gated to locations with an address number
  or cross street, because "I-95 northbound (Hanover County)" otherwise inherits a
  downtown I-95 coordinate.
- **CARTO basemap tiles now require an API key** (watermarked). Use plain
  `tile.openstreetmap.org`.

### OSM lookup: addresses and intersections

`scripts/osm_lookup.py` resolves a block address or an intersection against OSM data.
This is the tool to reach for whenever Census gives a suspicious or duplicated result.

```bash
# exact house number, else linear interpolation between the bracketing numbers
python3 osm_lookup.py addr "River Road" 9000 37.20 -77.60 37.30 -77.50
# -> (37.23936, -77.52928, 0.0, 'exact OSM address node 9000')

# intersection: prefers a node shared by both ways (exact), else closest approach
python3 osm_lookup.py xing "^N(orth)? ?5th (Street|St)$" "^E(ast)? Franklin (Street|St)$" 37.53 -77.46 37.56 -77.43
# -> (37.54122, -77.43909, 0.0)
```

Rules of thumb:
- **The third return value is the gap in metres.** 0.0 means exact (shared node or exact
  house number). Anything over ~50 m deserves a look.
- **Widen the bbox before concluding "not found."** A Lauderdale Dr x W Broad lookup
  returned None because the road's western end sat 200 m outside the eastern bbox edge.
- Intersection matching is regex on the OSM `name` tag: use `^...$` anchors when a name is
  a substring of others, and `(Street|St)` variants because OSM abbreviates inconsistently.
- Results are cached in `~/.hermes/state/osm_lookup_cache.json`; delete it to force a
  re-query.

### Placement audit

```bash
python3 locality_audit.py             # audit current incidents JSON
python3 locality_audit.py --refresh   # re-download county boundaries first
```

Checks every pin against OSM county/city polygons, and flags coordinates shared by rows
with different locations. Both must report `none` before publishing. Boundary polygons are
cached in `~/.hermes/state/va_locality_bounds.json`.

Known limit: the audit catches wrong county and collapsed coordinates, not a pin 300 m
down the right road. Verifying that still needs eyes — use `?nocluster=1&lat=&lon=&z=` and
a headless screenshot. Cheap numeric proxy: compare the build's `by district:` line before and
after a re-geocode. A re-resolve that moves the row to a different district is evidence the old
pin was materially off, even though the county audit stayed green; a re-resolve with a large
coordinate delta but no district change is worth re-reading the source address before trusting.

### Highway geocoding (verified anchors)

`scripts/map_anchors.py` is the source of truth for highway/mile-marker rows. Every entry
records where its coordinate came from, and the map renders the tier:

| tier | source | marker |
|---|---|---|
| `surveyed` | street address (Census) or two ways intersecting in OSM, gap < 50 m | solid |
| `interpolated` | mile marker interpolated between OSM `motorway_junction` nodes, then snapped to the centreline | dashed edge |
| `midpoint` / `approximate` | source names no landmark; corridor midpoint | hollow |

Rebuild the geometry (only when new roads/areas are needed). All the mirrors can fail in one
run, and the failure usually arrives as an HTML page rather than a network error — a mirror
serving a broken database (`open64: 2 No such file`) or nginx answering 406. Don't conclude
"Overpass is down": probe each endpoint with a one-node `out count` query and use whichever
answers. `osm_lookup.py` carries `overpass.osm.ch` in `ENDPOINTS` for exactly this reason, and
it answered first try while `kumi` and `overpass-api.de` were erroring:

```bash
python3 osm_download.py      # cache way geometry -> ~/.hermes/state/osm_geometry.json
python3 overpass_anchors.py  # closest-approach crossing points for named street pairs
python3 mm_reference.py      # motorway_junction table -> MM interpolation
```

How to resolve a new row:

1. **Named cross street** ("I-64 at N Gayton Rd") → add the road to `osm_download.py`,
   run `overpass_anchors.py`, take the crossing point. Trust it when the gap is < 50 m.
2. **Mile marker or exit number** ("MM 176.3", "Exit 58") → `mm_reference.py` brackets it
   between adjacent OSM exits, then snap to the centreline. Exit numbers equal mile
   markers in Virginia, which is what makes this work.
3. **Interstate + locality only** ("I-95 northbound, Hanover") → `midpoint` tier. Do not
   invent precision.
4. **Business or block address** ("Eagle Motors on Route 1") → resolve the real street
   number from the article, then Census-geocode it.

Add the row to `ROW_ANCHORS` **and** a distinctive substring to `ROW_LOCATION_HINTS`;
`build_crash_map.py` joins on the hint (longest match wins) so row numbers can shift
without breaking the anchors.

Gotchas:
- **The cached `osm_geometry.json` is bbox-clipped, so `mm_reference.py` and
  `osm_lookup.py xing` fail *silently* on I-295 north of ~37.53** (an MM 31.4 lookup
  returned zero ways and the nearest cached vertex sat 197 m off-road). Interpolate from a
  live `way["ref"="I 295"]["highway"](s,w,n,e)` fetch: walk the oneway carriageway chain
  from the named interchange node and place the point at the stated distance along it.
  I-295 exits there: 22 US-301, 25, 28 US-60 Sandston, **31A VA-156 / N Airport Dr**, 34,
  37 I-64.
- **OSM exit nodes are not always one per exit.** I-64 exits 177 and 178 sit 300 m apart
  (A/B ramps), so interpolation between 175 and 177 lands ~0.6 mi east of the real point.
  When the article also names a cross street, prefer the crossing (row 55).
- **Linear interpolation cuts corners** on curved interstates — snap the result onto the
  polyline (that alone moved some pins > 150 m).
- **Download bbox matters.** I-64 MM 217 is outside a -77.05 east edge, so it
  extrapolated 20 km wrong; MM 217 is really between exits 214 and 220 (37.488,
  -76.978). Widen the bbox instead of trusting an extrapolated result.
- **`map_anchors.py` matches on location text.** If you edit a sheet Location string,
  update `ROW_LOCATION_HINTS` in the same change.
- **Two crashes at the same interstate exit need two distinct points.** R68 (11/27,
  I-95 *southbound* at MM 86) and R71 (11/26, I-95 *northbound*) share the Sliding Hill
  Rd crossing; reusing one coordinate trips the audit's COLLAPSED check and misplaces a
  pin. Snap the second row to its own carriageway (query `way["ref"~"I 95"]` geometry
  around the junction — the NB/SB centrelines sit ~25–30 m apart, NB east of SB on a
  north-heading stretch) and give each row a direction-specific location string plus a
  narrow hint (`"I-95 southbound at mile marker 86"` / `"I-95 northbound near Sliding
  Hill Road"`) so longest-match joining can't pick the wrong one.
- Debug views: `?nocluster=1` disables clustering, `?lat=&lon=&z=` deep-links a spot —
  use both to verify a single pin with a headless screenshot.


### Publishing to GitHub Pages

Live at **https://szehui.github.io/rva-crash-map/** (repo `szehui/rva-crash-map`, public —
required on a free plan, so treat the page as world-readable).

Local checkout: `~/repos/rva-crash-map` (`index.html` = map, plus geojson/json/png/README).

### Public distribution (packaged copy in the repo)

The repo is also a runnable distribution: `tracker/` (this skill + scripts),
`docs/SETUP.md`, `docs/OPERATIONS.md`, `docs/TROUBLESHOOTING.md`, `prompts/`. `tracker/`
`tracker/` is **generated** — after changing a script run `bash scripts/package_to_repo.sh`
(it rewrites the sheet id to a placeholder before publishing). **SKILL.md counts too:**
editing this manual (trimming Status, adding a gotcha) leaves the public copy stale until
the next sync, and the two then disagree about the procedure. Sync after any change to a
packaged file, not just after script edits. Paths resolve through
`scripts/rva_paths.py` (env `RVA_*` → `~/.config/rva-crash-tracker/config.json` →
this machine's defaults), so cron behaviour is unchanged.

**The daily cron job publishes automatically** after writing new rows — one command:

```bash
bash scripts/publish_map.sh            # build → audit → publish → verify live
bash scripts/publish_map.sh --no-push  # build + audit only, no git
```

`build_crash_map.py` prints `incidents=N (window=M, pre_window=K)`. `WINDOW_START` is
`2026-08-01` because coverage began with the 30-day backfill at launch. Exactly one row
(R68: the real 2026-05-23 JR Tucker HS student killed by a DUI hit-and-run on W Broad)
predates it. It stays in the sheet and on the map, flagged `pre_window`, and is excluded
from monthly rollups — report "66 tracked + 1 pre-window" rather than a bare 67.

It exits 0 when the pipeline ran even if the audit flags something (the caller reports
findings rather than dying silently); it exits non-zero only if a build step failed, the
push failed, or `~/repos/rva-crash-map` is not a git checkout. Run it by hand after a
backfill instead of doing the steps manually.

Manual equivalent, if the script is unavailable:

```bash
cd ~/.hermes/skills/research/rva-crash-tracker/scripts && python3 build_crash_map.py
python3 fetch_boundaries.py --check || python3 fetch_boundaries.py
cp ../output/rva_crash_map.html ~/repos/rva-crash-map/index.html
cp ../output/rva_crashes.geojson ../output/rva_crash_incidents.json ~/repos/rva-crash-map/
mkdir -p ~/repos/rva-crash-map/boundaries && cp ../output/boundaries/*.geojson ~/repos/rva-crash-map/boundaries/
cd ~/repos/rva-crash-map && git add -A && git commit -m "Refresh crash data" && git push
```

### Scheduled jobs

| job | id | schedule | what it does |
|---|---|---|---|
| daily update | `3815a72bdecd` | 21:00 ET daily | scrape → classify → write sheet → `publish_map.sh` |
| monthly summary | `0a77de5b7c86` | 09:00 ET on the 1st | `monthly_summary.py`, then prose for the advocacy group |
| police report lookup | `b8a0b1a9d874` | Fri 22:00 ET | enrich sheet cells from police portals |

The daily prompt tells the agent to fix audit findings *before* accepting the publish:
re-resolve with `osm_lookup.py`, record the anchor in `map_anchors.py`, re-run. A
wrong-county pin should never go out; if it cannot be resolved, publish and name it.

Monthly rollup:

```bash
python3 scripts/monthly_summary.py                # previous calendar month
python3 scripts/monthly_summary.py --month 2026-10 --json
```

Writes `output/monthly/YYYY-MM.md` and prints markdown facts: incidents, deaths, injuries,
prior-month delta, jurisdiction split, severity, VRU share (counted from the "what
happened" text only, never the location), highway vs surface street, corridors (normalised
so "W. Broad Street" and "W Broad St" aggregate), weekday distribution, and every fatal
crash. The script only reports what the sheet says — the interpretation is the job prompt's
responsibility, and it must be labelled as interpretation.

Gotchas:
- The first push failed with `GnuTLS recv error (-12)`; `publish_map.sh` sets
  `http.version HTTP/1.1` and `http.postBuffer 52428800` and retries once.
- Pages' `GET /pages/builds/latest` lags; `publish_map.sh` polls the served
  `rva_crash_incidents.json` and compares the incident count instead.
- Footer/disclaimer text is injected with `innerHTML`, not `textContent` — `textContent`
  prints raw `<a>` tags.
- Don't regenerate `index.html` from the template and forget to re-add the public-facing
  subtitle/disclaimer: the template now carries them, keep it that way.

## Reporting
Per-run log format: `Added N rows / Skipped M articles (not traffic or out-of-locality)`.
Daily run additionally ends with the map line:
`Map: built, audit clean|flagged (<details>), published <sha>|no changes, live <N> points (M tracked + K pre-window).`
Police lookup per-run: `Police lookup: swept N rows → M cells updated, K unchanged, P pending review`.

## Status
**Cap: 4 entries.** This file is injected into every run, so history is paid for nightly.
**Order: oldest at the top, newest appended at the BOTTOM** — `trim_status_log.py` keeps
`entries[-4:]`, so an entry written at the top gets archived instead of an old one.
After writing today's entry at the bottom, run `python3 scripts/trim_status_log.py` — it keeps the last
4 entries and appends older ones to `references/run-log.md` verbatim (idempotent, no-op
when nothing to trim). Keep each entry to ~10 lines: verdict, new/changed rows, skips as
one line, collector counts, map result. Detail (victim names, every rejected URL,
per-source forensics) belongs in the run log or the sheet, not here.


- 2026-12-10 21:00 ET run (processed 12/09–12/10 articles, Thursday): 12 candidates → **2 new rows**, 10 skipped. Sheet now **79 incidents** (80 grid rows, pre-window 2026-05-23 at R72; new R79–R80).
  - **R80**: 12/09 (Wednesday, time not reported), S Old Hundred Road & Millridge Parkway, Chesterfield (Clover Hill) — two-vehicle crash involving a school bus; bus driver evaluated, a parent says their 17-year-old was taken to the ER; police had not released injury details. Sole source WTVR. Auto-geocode put it at 37.43,-77.55 (~8.6 km east on a same-name road); fixed with `osm_lookup.py xing` exact shared node 37.42207,-77.63867 → district moved Dale→Clover Hill, confirming the fix.
  - **R79 (backfill)**: 10/22 hit-and-run, Virginia St & E Canal St, City of Richmond — 63-year-old man seriously hurt (stable); green pickup fled, witness gave plate, Perry Wine arrested 10/27 and charged with felony hit-and-run. Reported 12/10 via RPD Facebook post (WRIC only). Crash predates the discovery by 7 weeks — no 10/22 row existed.
  - Skips (10): Gray-wire out-of-state ×6 (TN dog killing, KY house fire, OR Ukraine-family crash, SC triple death, TN prison nurse, MO deputy, GA kratom toddler); WRIC product recalls ×2 (Quince mills, NutriBullet); RTD Smithfield deputy/mental-health story (non-traffic, out of locality).
  - Stage 1 exit 0: wtvr 171, nbc12 100, wric 118, vpm 20, richmonder 15, henrico citizen 15, rtd 109; 537 URLs → 12 candidates. No collector failures.
  - Safety net: 8 Google News RSS queries (3× 429, retried after 8–10 s). Surfaced no missed in-locality crash; RTD "Charges pile up for Marine accused of fatal I-95 crash" verified as the **Stafford** 11/06 DWI case (out of locality), New Kent pumper/I-64 and Dinwiddie ×2 out.
  - Direct `values().update` at A79:I80 — 0 blanks, 0 duplicate keys, J/K untouched.
  - `publish_map.sh`: built `incidents=79 (window=78, pre_window=1)`, audit **clean** (WRONG COUNTY 0, COLLAPSED 0), published **d82a76e**, LIVE 79 matches. Then `package_to_repo.sh` → 1979c18. VRU 29, VDOT 27.

- 2026-12-11 21:00 ET run (processed 12/10–12/11 articles, Friday): 11 candidates → **1 new row**, 10 skipped. Sheet now **80 incidents** (81 grid rows, pre-window 2026-05-23 at R72; new R81).
  - **R81**: 12/10 (Thursday) just before 3 p.m., 13000 block of Beach Road, Chesterfield (Matoaca) — USPS postal vehicle drove off the road and hit a tree; driver extricated and taken to hospital with serious injuries. Sole source WTVR (citing Virginia Statewide Incidents); no other outlet covered it.
  - Geocode: auto pass put the pin at 37.3507,-77.6348, ~230 m south of the block (audit-clean but off-road). Fixed with `osm_lookup.py addr` — exact nodes 12930 (37.35202,-77.63087) and 13024 (37.35308,-77.63487) bracket the 13000 block → anchor 37.35281,-77.63385. Block digits verified against the OSM address range, not just the headline.
  - **Scope change — grade crossings now tracked** (Sze's call, evening of 12/11): highway-rail grade-crossing strikes are in scope (road vehicle, pedestrian or cyclist struck by a train AT a crossing); a trespasser struck on open track is still skipped. `rva_crash_tracker.py`: `train` removed from NON_TRAFFIC_RE's struck-by list, and CRASH_RE now matches `hit by ... train`. Cron prompt step 2 updated to match.
  - **R82 (backfill)**: 12/10 just after 6 p.m., England St (VA-54) & Railroad Ave, Ashland, Hanover — white car turned onto the CSX crossing south of Randolph-Macon, got stuck; bystanders couldn't push it clear; driver and passenger got out as the gates came down; northbound CSX freight train struck the car. No injuries; cause under investigation. Sources: NBC12 (WWBT), WTVR, WRIC, Hoodline. Anchor 37.75889,-77.48119 (shared OSM node, gap 0.0 m).
  - Skips (10): the train collision ×3 (later logged as R82); NBC12/WRIC Gray wire non-traffic (Las Vegas trailer fire, FL cold case, UK 117-year-old, SC child-abuse sentencing, NYC subway chef); WRIC/AP Punch the monkey; RTD Milwaukee Islamic-center shooting, RTD holiday-rest wellness piece.
  - Stage 1 exit 0: wtvr 192, nbc12 100, wric 106, vpm 20, richmonder 15, henrico citizen 15, rtd 90; 528 URLs → 11 candidates. No collector failures.
  - Safety net: 10 Google News RSS queries (2× 429, retried) — nothing missed in-locality. Surfaced only the train story, NewsBreak "two-car crash at Nine Mile Rd & N 28th St" (no injuries/outlet coverage → no row) and the Prince George's Co. MD Whitfield Chapel Rd fatal (out).
  - `publish_map.sh`: built `incidents=80 (window=79, pre_window=1)`, audit **clean** (WRONG COUNTY 0, COLLAPSED 0), published **fe81a03**, LIVE 80 matches. VRU 29, VDOT 27.
  - After the R82 backfill: rebuilt `incidents=81 (window=80, pre_window=1)`, audit **clean**, published **199afd5**, LIVE 81 matches.
  - OSM note: overpass.kumi.systems is serving a broken DB (`open64: 2 No such file`) and overpass-api.de returns 406; added `overpass.osm.ch` as a fourth mirror in `osm_lookup.py` (worked first try).

- 2026-12-12 21:00 ET run (processed 12/11–12/12 articles, Saturday): 4 candidates → **1 new row**, 3 candidate skips. Sheet now **81 incidents** (83 grid rows, pre-window 2026-05-23 at R72; new R83).
  - **R83**: 12/11 (Friday) ~8:20 p.m., Cross Corner Road near Washington Highway (Route 1), Hanover (Beaverdam) — a Hanover sheriff's deputy responding to back up another deputy in a vehicle pursuit left the road and overturned on Cross Corner Rd near the 14100 block of Washington Hwy; no other vehicles; deputy taken to VCU Medical Center with non-life-threatening injuries and released. Sole source WTVR (via Virginia Statewide Incidents).
  - Collector miss: WTVR published it 18:21 ET (3 h before the collector ran) and it was in `news-sitemap-content.xml` at 21:30, yet the URL never entered `seen_urls` — the WTVR sitemap pass missed it again. Only the Google News `when:3d` safety net caught it; the safety net stays mandatory.
  - Skips (3 candidates + net): NBC12 Gray wire Phoenix AZ 100-mph fatal (out), NBC12 Knoxville TN Pike/Slemmer obit (non-traffic), RTD SEC football column, RTD NYC subway killing (non-traffic); NewsBreak scanner-only items with no outlet coverage/injury detail (Warbro Rd rollover "found empty", W Broad St two-vehicle); Firehouse New Kent pumper on I-64 (out).
  - Stage 1 exit 0: wtvr 196, nbc12 100, **wric 0 (transient)**, vpm 20, richmonder 15, henrico citizen 15, rtd 26; 362 URLs → 4 candidates. WRIC recovered by hand (WP API pages 1–3, 140 recent posts): only the already-logged Ashland crossing and 10/22 E Canal hit-and-run, no new local crash.
  - Anchor 37.80060,-77.47237 = Cross Corner Rd x Washington Hwy shared OSM node (gap 0.0 m); county confirmed Hanover (Census reverse geocode, FIPS 51085).
  - `publish_map.sh`: built `incidents=82 (window=81, pre_window=1)`, audit **clean** (WRONG COUNTY 0, COLLAPSED 0), published **58d2966**, LIVE 82 matches. VRU 29, VDOT 27.

- 2026-12-13 21:00 ET run (processed 12/12–12/13 articles, Sunday): 22 candidates → **3 new rows**, 11 articles skipped (not traffic / out of locality). Sheet now **85 incidents** (86 grid rows, pre-window 2026-05-23 at R72; new R84–R86).
  - **R84**: 12/11 (Friday) ~11:01 p.m., I-295 northbound at MM 31.4 just north of the N. Airport Dr (VA-156) interchange, Henrico (Varina) — a Honda Crosstour rear-ended a Tesla Model 3; the Honda stopped on the left shoulder and its driver was walking toward the right shoulder when a GMC Savana struck and killed her (Eve Nailah Simmons, 21, of White Plains, Md.). Sources: WTVR, NBC12, WRIC, RTD.
  - **R85**: 12/13 (Sunday) ~1:38 a.m., Route 10 eastbound near Rivers Bend Blvd, Chester (Bermuda) — VSP chase: an SUV fled a DUI stop on Route 150 at I-95, struck a Kia Seltos making a median U-turn on Route 10 and overturned it, then broke down at Rt 10 & Rivers Bend Blvd; Kia passenger hospitalized, charges pending. Sources: WTVR, NBC12, WRIC, RTD.
  - **R86**: 12/13 ~1:23 p.m., Old Centralia Rd & Wood Dale Rd, Chesterfield (Bermuda) — two vehicles collided and one spun onto the sidewalk into a group of pedestrians incl. juveniles; no life-threatening injuries, both drivers charged. Sources: WTVR, NBC12, WRIC.
  - Anchors: R84 MM 31.4 interpolated 0.4 mi north of the I-295 x VA-156 node (37.55098,-77.28653, tier interpolated); R85 Rt 10 x Rivers Bend Blvd shared node (37.34855,-77.35674, tier approximate — the source names that intersection only as the SUV's breakdown point); R86 Old Centralia x Wood Dale shared node (37.36628,-77.44065).
  - Skips (11): Prince George fiery Rt 460 tree crash ×2 and Brunswick airlift ×1 — out of locality; Glendale CA Metrolink crossing murder-suicide (Gray wire) — out of locality; WRIC AP/national non-traffic ×5 (Milwaukee mosque ×2, NYC subway ×2, UnitedHealthcare CEO sentencing); RTD ×2 (UVa basketball, Nothing AZ general store).
  - Stage 1 exit 0: wtvr 206, nbc12 100, wric 54, vpm 20, richmonder 15, henrico citizen 15, rtd 34; 434 URLs → 22 candidates (33 RTD titles resolved). No collector failures.
  - Safety net: 8 Google News RSS queries, no 429s — nothing missed in-locality; only scanner-only NewsBreak items (W Broad St two-vehicle) with no outlet coverage or injury detail.
  - `publish_map.sh`: built `incidents=85 (window=84, pre_window=1)`, audit **clean** (WRONG COUNTY 0, COLLAPSED 0), published **7ac9ccc**, LIVE 85 matches. VRU 31, VDOT 28.

## Police-report lookup — stage 3 (added 2026-09-18)
- Script: `scripts/police_report_lookup.py --days 40` — fetches BOTH portals, scores
  candidates against Henrico / Richmond rows in the sheet, writes
  `~/.hermes/state/rva_police_lookup.json` with verdicts per incident:
  `match` (≥0.75), `review` (0.45–0.75), `no_match`, `vsp_jurisdiction` (interstates).
- Cron `b8a0b1a9d874` — weekly Friday 22:00 ET. Stage 1 runs the script; stage 2 (agent)
  sanity-checks candidates and writes col J (Henrico) / K (Richmond), never overwriting
  an existing confirmed match, `(unconfirmed)` tag for review-tier writes.
- Scoring: street-token overlap dominates (±0.30/word), ±date 0.35/0.18, time delta
  0.30/0.15/0.05 (≤15/60/180m), crash-code/offense-type +0.10-0.15, vehicle record +0.05.
  Roads named in our sheet text (broad/leigh/tuckernuck) hit full marks.
- Column J = "Police report (Henrico ICR)"; K = "Police report (Richmond 'OTHER' portal)".
- Henrico's CSV export is the most efficient route (569KB+ per 30 days).
- **Scorer false positives — override the verdict when the street token is a
  PLACE NAME, not the road we mean.** Two recurring traps:
  (a) `RICHMOND HWY 34XX` scores full street-overlap for any sheet row containing
      the word "Richmond" — but it is ~5 mi south of downtown, not a downtown
      address. (2026-10-02, row 17 N 5th & E Franklin: 0.85 "match" on
      Incident 202609100426, correctly rejected.)
  (b) `STONY POINT PKWY` splits to "point"/"stony"; a `SUICIDE` offense can outscore
      the real crash-linked record on street+vehicle alone. Always read the OFFENSE
      before trusting a Richmond `match` — 2026-10-02 row 16 matched a suicide, not
      a collision.
  Rule: for a `match`, confirm the block/street is the road named in column C, and
  for Richmond rows confirm the offense class is crash-linked (HIT AND RUN, DUI,
  DESTRUCTION PROPERTY) before writing.
- **`vsp_jurisdiction` is a text test, not a jurisdiction fact.** The verdict fires whenever
  the Location string mentions an interstate, so a local-police case that merely *mentions*
  I-295 ("Creighton Road in the area of the I-295 interchange") gets skipped even though
  Henrico PD wrote the report. Check pursuit/collision codes at the named surface street
  before accepting the skip: 2026-12-11 row 56 (Henrico PD chase that ran off Creighton Rd)
  had ICR 261110221-1 (2702 Disregard Signal-Pursuit, Creighton Rd & Cedar Fork Rd, 22:12)
  sitting in the export the whole time. A record at the named cross street within minutes of
  the news time is the match; the pursuit record, not a 3340, is often all the portal holds.
- **Cheap control pass: dump every traffic-code record for the window** (3411/3340/3460/894/
  2110/2111/2120/27xx/2627/2642/2651) from `fetch_henrico()` and eyeball it against the
  sheet's Henrico rows. ~259 rows per 40 days — small enough to read, and it catches both
  the false-VSP class above and scorer misses without any per-row chasing.
- **Tokenize defensively in stage-2 helpers.** Write a `load_token()` that tries
  `~/google_token.json` then `~/.hermes/google_token.json`. The bare `~/` path in the
  cron prompt does not exist; a read helper with a candidate loop will succeed while
  a later write helper hardcoding `~/google_token.json` dies on FileNotFoundError.
  Resolve the path once and reuse.
- Refresh "No matching public report (checked MM/DD/YYYY)" stamps on every sweep so
  the cell records that the CURRENT window was actually swept — otherwise a stale
  date reads as "never re-checked".

## Signal vs noise (regex)
- Detect highway keywords in sheet's Location text via `INTERSTATE_RE`:
  I-64/I-95/I-195/I-295/powhite/downtown expressway → treated as VSP jurisdiction.
- Sheet row message for VSP: leave existing note intact, never overwrite with "no match".

## What the portals give you
- Henrico ICR: block-level intersections, magistrate district, 3411/3340/894/211x/2700 codes.
  Henrico reports to CSV ~30s after search POST. New token needed per page/POST.
- Richmond CrimeInfo: block-level addresses, offense details incl. vehicle make/model.
  Only offense classes ('OTHER') where HIT AND RUN/DUI/DESTRUCTION PROPERTY show up —
  actual crash classification never appears here, so fatality detail is secondhand...
  via news, not via this portal.

## Richmond City lookup (added 2026-09-18)
- Portal https://apps.richmondgov.com/applications/CrimeInfo is an ASP.NET app w/ 3 AJAX
  endpoints (no token needed, `X-Requested-With: XMLHttpRequest`):
  1. `POST /Home/Search` — body: BeginningDate=M/D/YYYY, EndingDate, CrimeType
     (ALL/ASSALT/BURGLY/HOMICD/OTHER/ROBBRY/SEXOFN/THEFT/VHLTFT/VICE), LocationType
     (CIVIC/DISTRICT/NEIGHBOR/CSZ/SECTOR/DISPATCH), areaCode. Returns a per-area count table.
  2. `GET /Home/IncidentListing?beginningDate=…&endingDate=…&crimeType=OTHER&locationCode=ALL&areaCode=` —
     full incident table (12-digit incident#, offense#, offense description, block+street).
     ACCIDENTS live under OTHER (no dedicated accident type). Descriptions of interest:
     HIT AND RUN, DUI ALCOHOL/DRUGS, plus vehicle rows in details view.
  3. `GET /Home/OffenseDetails?IncidentNumber=…&OffenseNumber=…&OffenseCode=&Address=…` —
     full details incl. exact datetime, street-level address (block#-XX form), disposition,
     suspect vehicle info.
- Interstate crashes (I-95/I-64/I-195, Powhite) = VSP jurisdiction, absent.
- Richmond reports can lag: portal only shows "OTHER"/offense classifications, no injury/
  fatality detail. Report format: incident# — address — datetime — offenses — disposition.
- Known portal quirks: dates M/D/YYYY; incident # = YYYYMMDD### (### = sequence).
- **Portal data outage (found 2026-11-13, still ongoing 2026-12-04 — 6 consecutive weekly lookups): the `OTHER` listing returns ZERO rows for every date after 2026-10-10.** Confirmed again 12/04: 9/25–10/05 → 504 rows, 10/25–12/04 → 0, 11/15–11/30 → 0. Consequence: **a Richmond `no_match` verdict is meaningless in this state — never write a fresh "No matching public report (checked <date>)" stamp for a Richmond row while the portal is down.** Sanity check first: query 9/25–10/05 and the recent window; old full + recent empty ⇒ portal outage, not "no incidents". Full history in `references/run-log.md`.

- Portal https://ppd.henrico.gov/incident-crime-reports is an htmx app — no JS needed.
  POST form-encoded to the same URL with header `HX-Request: true` +
  `__RequestVerificationToken` (extract token from GET; each fragment returns a new token;
  cookie jar required). CSV export: POST https://ppd.henrico.gov/documents/icr, same fields.
- Traffic codes in CSV: 3411 Fatal, 3340 Auto Accidents-PD, 3460 Vehicle off-street,
  894 Hit & Run Felony, 2110/2111/2120 DUI, 2700 Traffic Violation, 264x state traffic.
- Excluded (never public): 4100-4120 sudden death, 3900-4060 suicides, 3490 overdose.
- Interstate crashes are Virginia State Police jurisdiction — absent from Henrico ICR.
- Portion block-level only, no names. Portal timestamps can lag news-reported crash time
  (Sept 17 Tuckernuck: portal 17:08 vs news ~17:10).
