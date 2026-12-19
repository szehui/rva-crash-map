#!/usr/bin/env python3
"""
Build the RVA Crash Tracker map visualization from the Google Sheet.

Pipeline:
  1. Read Crashes!A2:I500 from the tracker sheet.
  2. Resolve each Location to lat/lon using a persistent cache
     (default ~/.hermes/state/rva_map_geocode.json):
       a. exact cache hit
       b. US Census geocoder (best for street addresses / intersections)
       c. Photon geocoder restricted to the Richmond-metro bbox
          (Photon alone will happily return a same-named street in another state)
       d. curated highway/interchange anchors (mile markers, ramps)
       e. locality centroid, flagged approx=True
  3. Write output/rva_crash_map.html (Leaflet), output/rva_crashes.geojson, and
     output/rva_crash_incidents.json.

Usage:
  python3 build_crash_map.py                 # build with cache, geocode new locations
  python3 build_crash_map.py --no-geocode    # skip network, approx for unknown
  python3 build_crash_map.py --refresh-cache # re-geocode everything

Screenshot (headless Chromium, no display needed):
  python3 -m http.server 8791 --bind 127.0.0.1 --directory output &
  ~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome --headless --no-sandbox \
      --disable-gpu --hide-scrollbars --window-size=1600,1000 --virtual-time-budget=15000 \
      --screenshot=output/rva_crash_map.png http://127.0.0.1:8791/rva_crash_map.html
"""
import argparse
import datetime
import difflib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from urllib.parse import quote
from urllib.request import Request, urlopen

from google.auth.transport.requests import Request as GRequest
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from map_anchors import load_anchors, match as match_anchor

import rva_paths as paths

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = paths.OUTPUT_DIR
# Coverage began with a 30-day backfill from launch, so tracked crashes start in late
# August. One real 2026-05-23 crash was logged during setup; it is plotted but flagged
# pre_window so reports can separate it (66 tracked + 1).
WINDOW_START = paths.WINDOW_START
TOKEN = paths.TOKEN
CACHE = paths.GEOCODE_CACHE
TEMPLATE = paths.TEMPLATE

LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = 37.15, 37.95, -78.05, -77.05
UA = {"User-Agent": "Mozilla/5.0 (RVA-Crash-Tracker map builder)"}

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def coverage_label(incidents, today=None):
    """Subtitle coverage span, derived at build time (replaces a hardcoded string).

    Start = month of the earliest plotted incident. End = the later of the latest
    plotted incident's month and the build month, because the daily run keeps
    covering forward even in a month with no new crash yet. Appends the
    pre-window count so the tracked total is never overstated.
    """
    today = today or datetime.date.today()
    dates = sorted(d for d in (str(x.get("date") or "")[:10] for x in incidents)
                   if len(d) == 10 and d[4] == "-" and d[7] == "-")
    if not dates:
        return "no incidents"
    lo = (int(dates[0][:4]), int(dates[0][5:7]))
    hi = max((int(dates[-1][:4]), int(dates[-1][5:7])), (today.year, today.month))
    if lo == hi:
        span = f"{_MONTHS[lo[1] - 1]} {lo[0]}"
    elif lo[0] == hi[0]:
        span = f"{_MONTHS[lo[1] - 1]}–{_MONTHS[hi[1] - 1]} {hi[0]}"
    else:
        span = f"{_MONTHS[lo[1] - 1]} {lo[0]}–{_MONTHS[hi[1] - 1]} {hi[0]}"
    pre = sum(1 for x in incidents if x.get("pre_window"))
    if pre:
        span += f" ({pre} pre-window case{'s' if pre != 1 else ''})"
    return span

LOCALITY_ALIASES = {
    "Richmond": "City of Richmond",
    "Henrico": "Henrico County",
    "Hanover": "Hanover County",
    "Chesterfield": "Chesterfield County",
}

# Curated anchors for locations no geocoder resolves (highways, ramps, vague references).
# Match on all `keys` appearing (case-insensitive) in the location string.
ANCHORS = [
    (("i-95", "lewistown"), 37.730, -77.442, "I-95 Exit 89 / Lewistown Rd, Hanover"),
    (("i-95", "chamberlayne"), 37.566, -77.452, "I-95 Exit 79 / Chamberlayne Ave"),
    (("i-95", "seventh" ), 37.535, -77.432, "7th St overpass, downtown Richmond"),
    (("i-95", "bensley"), 37.442, -77.462, "I-95 MM 67, Bensley"),
    (("i-95", "ruffin mill"), 37.305, -77.395, "Exit 58 Ruffin Mill Rd, Chesterfield"),
    (("i-95", "288"), 37.435, -77.462, "Rt 288 / I-95 interchange"),
    (("i-64", "parham"), 37.622, -77.560, "I-64 MM 182 / Parham Rd"),
    (("i-64", "250"), 37.638, -77.630, "I-64 Exit 178 / Rt 250 Short Pump"),
    (("i-64", "gayton"), 37.645, -77.640, "I-64 MM 176.3 / N Gayton Rd"),
    (("i-64", "i-95"), 37.545, -77.443, "I-64/I-95 downtown interchange"),
    (("i-64", "217"), 37.442, -77.060, "I-64 MM 217 (New Kent line area)"),
    (("i64", "217"), 37.442, -77.060, "I-64 MM 217 (New Kent line area)"),
    (("i-295", "portugee"), 37.525, -77.300, "Portugee Rd, eastern Henrico"),
    (("i-295", "creighton"), 37.545, -77.340, "Creighton Rd / I-295, eastern Henrico"),
    (("i-295", "eastern"), 37.520, -77.300, "I-295 eastern Henrico"),
    (("woods edge",), 37.345, -77.405, "I-95 Exit 58 / Woods Edge Rd, Chesterfield"),
    (("i-295",), 37.585, -77.430, "I-295 in Henrico"),
    (("288", "courthouse"), 37.505, -77.640, "Rt 288 / Courthouse Rd, Midlothian"),
    (("new market", "turner"), 37.470, -77.330, "New Market Rd (Rt 5), Varina"),
    (("nuckols", "295"), 37.655, -77.578, "Nuckols Rd / I-295 overpass"),
    (("lakeridge",), 37.720, -77.450, "Lakeridge Pkwy off Lewistown Rd, Hanover"),
    (("washington highway",), 37.733, -77.471, "Rt 1 / Washington Hwy, Ashland"),
    (("glen allen",), 37.666, -77.506, "Glen Allen"),
]
LOCALITY_CENTROID = {
    "City of Richmond": (37.545, -77.460),
    "Henrico County": (37.610, -77.500),
    "Chesterfield County": (37.430, -77.550),
    "Hanover County": (37.760, -77.470),
    "Charles City County": (37.370, -77.070),
}
CITY_FOR = {
    "Henrico County": ["Henrico", "Richmond", "Glen Allen"],
    "Chesterfield County": ["Chesterfield", "Midlothian", "Chester", "Richmond"],
    "Hanover County": ["Ashland", "Hanover", "Mechanicsville", "Glen Allen"],
    "City of Richmond": ["Richmond"],
    "Charles City County": ["Charles City"],
}


def sheets_client():
    td = json.load(open(TOKEN))
    creds = Credentials(token=td.get("token"), refresh_token=td.get("refresh_token"),
                        token_uri=td.get("token_uri"), client_id=td.get("client_id"),
                        client_secret=td.get("client_secret"), scopes=td.get("scopes"))
    if creds.expired and creds.refresh_token:
        creds.refresh(GRequest())
        td["token"] = creds.token
        td.pop("expiry", None)  # never persist expiry (Hermes rewrites this file)
        json.dump(td, open(TOKEN, "w"), indent=2)
    return build("sheets", "v4", credentials=creds)


def census(street, city):
    url = ("https://geocoding.geo.census.gov/geocoder/locations/address?"
           f"street={quote(street)}&city={quote(city)}&state=VA"
           "&benchmark=Public_AR_Current&format=json")
    try:
        with urlopen(Request(url, headers=UA), timeout=15) as r:
            d = json.loads(r.read().decode())
        m = d.get("result", {}).get("addressMatches", [])
        if m:
            c = m[0]["coordinates"]
            return {"lat": c["y"], "lon": c["x"], "display": m[0]["matchedAddress"], "approx": False}
    except Exception:
        pass
    return None


def photon(q):
    url = f"https://photon.komoot.io/api/?q={quote(q)}&limit=5&lang=en"
    try:
        with urlopen(Request(url, headers=UA), timeout=15) as r:
            d = json.loads(r.read().decode())
    except Exception:
        return None
    for f in d.get("features", []):
        lon, lat = f["geometry"]["coordinates"][:2]
        if LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX:
            p = f["properties"]
            label = ", ".join(x for x in [p.get("name"), p.get("street"), p.get("city"), p.get("county")] if x)
            return {"lat": lat, "lon": lon, "display": label, "approx": False}
    return None


def street_candidates(loc):
    base = re.sub(r"\s*,?\s*(Henrico County|Chesterfield County|Hanover County|"
                  r"City of Richmond|Charles City County)\s*$", "", loc, flags=re.I)
    out = []
    m = re.match(r"(\d+)(?:st|nd|rd|th)?\s+block of\s+(.+)", base, re.I)
    if m:
        out += [f"{m.group(1)} {m.group(2)}", m.group(2)]
    for sep in (" & ", " and "):
        if sep in base:
            a, b = base.split(sep, 1)
            out += [a.strip(), b.strip()]
            break
    out.append(base)
    cleaned = []
    for s in out:
        s = re.sub(r"\(.*?\)", "", s)
        s = re.split(r"\s+(?:near|just south of|just north of|area of|in the area of)\s+", s, flags=re.I)[0]
        s = s.strip(" ,.-")
        if s and s not in cleaned:
            cleaned.append(s)
    return cleaned


def anchor_for(loc):
    for keys, lat, lon, why in ANCHORS:
        if all(k in loc.lower() for k in keys):
            return {"lat": lat, "lon": lon, "display": f"APPROXIMATE ({why})", "approx": True}
    return None


def geocode(loc, locality):
    got = anchor_for(loc)
    if got:
        return got
    for cand in street_candidates(loc):
        for city in CITY_FOR.get(locality, ["Richmond"]):
            got = census(cand, city)
            if got:
                return got
            time.sleep(0.15)
    clean = re.sub(r"^\d+(?:st|nd|rd|th)?\s+block of\s+", "", loc, flags=re.I)
    got = photon(clean + ", Virginia")
    if got:
        return got
    lat, lon = LOCALITY_CENTROID.get(locality, (37.55, -77.48))
    return {"lat": lat, "lon": lon, "display": f"APPROXIMATE ({locality} centroid)", "approx": True}


def best_cached(loc, cache):
    if loc in cache:
        return cache[loc]
    def norm(s):
        s = s.lower()
        s = re.sub(r"\([^)]*\)", " ", s)
        # qualitative tails add noise, not signal: "near X", "in front of Y"
        s = re.split(r"\b(?:near|in front of|just south of|just north of|in the area of)\b", s)[0]
        s = re.sub(r"\b(intersection of|block of|the|henrico county|chesterfield county|"
                   r"hanover county|city of richmond|richmond|henrico|hanover)\b", " ", s)
        s = re.sub(r"[^a-z0-9 ]", " ", s)
        return " ".join(s.split())
    ranked = sorted(((difflib.SequenceMatcher(None, norm(loc), norm(k)).ratio(), k) for k in cache),
                    reverse=True)
    if ranked and ranked[0][0] >= 0.85:
        return cache[ranked[0][1]]
    return None


NEG_RE = re.compile(r"^(none|no one|no injur|nobody|n/?a|not reported|unknown)\b")
KILLED_RE = re.compile(r"^(\d+)?\s*(killed|dead|deceased|fatalit)")


def num(s):
    """Count of injured from an 'Injuries' cell.

    Numbers inside parentheses are context, not counts: 'None reported (the
    80-year-old mother whose bedroom was struck was not injured)' was being
    counted as 80 injuries. Strip parentheticals first, then treat a leading
    negation or an 'N killed' cell (a death, not an injury) as zero.
    """
    s = (s or "").strip().lower()
    if not s:
        return 0
    core = re.sub(r"\([^)]*\)", " ", s).strip(" .;,-")
    if NEG_RE.match(core):
        return 0
    if KILLED_RE.match(core):
        return 0
    m = re.search(r"\d+", core)
    return int(m.group()) if m else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-geocode", action="store_true")
    ap.add_argument("--refresh-cache", action="store_true")
    args = ap.parse_args()

    cache = {}
    if os.path.exists(CACHE) and not args.refresh_cache:
        cache = json.load(open(CACHE))

    sheet_id = paths.sheet_id()
    sh = sheets_client()
    rows = sh.spreadsheets().values().get(
        spreadsheetId=sheet_id, range="Crashes!A2:I500").execute().get("values", [])

    anchors = load_anchors()
    incidents, missing = [], 0
    for i, r in enumerate(rows, start=2):
        r = (r + [""] * 9)[:9]
        date, tm, loc, locality, what, inj, fat, src, links = r
        locality = (locality or "").strip()
        locality = LOCALITY_ALIASES.get(locality, locality)
        # A vague string like "I-95 northbound (Hanover County)" must not inherit a
        # coordinate from a fuzzy cache hit on a different I-95 segment, so fuzzy
        # reuse is limited to locations with an address number or a cross street.
        specific = bool(re.search(r"\b\d{3,}\b", loc)) or "&" in loc or " and " in loc.lower()
        # Verified row anchors beat everything: they came from real OSM geometry, a
        # mile-marker interpolation, or a confirmed street address.
        g = None
        hit = match_anchor(loc, anchors)
        if hit:
            lat, lon, conf, how = hit
            g = {"lat": lat, "lon": lon, "display": f"{conf.upper()} ({how})",
                 "approx": conf != "surveyed", "confidence": conf, "how": how}
        g = g or cache.get(loc) or anchor_for(loc) or (best_cached(loc, cache) if specific else None)
        if not g and not args.no_geocode:
            if specific:
                g = geocode(loc, locality)
            else:
                # Vague reference ("I-95 northbound (Hanover County)"): a geocoder will
                # snap it to some arbitrary point on the highway, often in the wrong
                # jurisdiction. Locality centroid + approx flag is the honest answer.
                lat0, lon0 = LOCALITY_CENTROID.get(locality, (37.55, -77.48))
                g = {"lat": lat0, "lon": lon0,
                     "display": f"APPROXIMATE ({locality} centroid)", "approx": True}
            cache[loc] = g
            print(f"  geocoded: {loc[:60]} -> {g['lat']:.4f},{g['lon']:.4f}{' (approx)' if g['approx'] else ''}")
        if not g:
            missing += 1
            lat, lon = LOCALITY_CENTROID.get(locality, (37.55, -77.48))
            g = {"lat": lat, "lon": lon, "display": "APPROXIMATE (no geocode)", "approx": True}
        f, j = num(fat), num(inj)
        incidents.append({
            "row": i, "date": date, "time": tm, "location": loc, "locality": locality,
            "what": what, "injuries": inj, "fatalities": fat, "fatal_n": f, "inj_n": j,
            "severity": "fatal" if f else ("injury" if j else "property"),
            "sources": src, "links": links, "lat": g["lat"], "lon": g["lon"],
            "approx": bool(g.get("approx")), "month": (date or "")[:7],
            # The sheet keeps one genuinely-reported 2026-05-23 crash from before
            # tracking began. It stays on the map, but counts as pre-window so the
            # daily report can say "66 tracked + 1 earlier" instead of a bare 67.
            "pre_window": bool(date) and date < WINDOW_START,
            "geo_confidence": g.get("confidence", "approximate"),
            "geo_how": g.get("how", g.get("display", "")),
            "district": None,
        })

    # ---- district attribution (point-in-polygon against overlay boundaries) ----
    BOUNDS_DIR = os.path.join(OUT_DIR, "boundaries")
    # locality -> (boundary file, label, name field, formatter). Attribution only
    # searches the crash's own locality, so a pin near a border cannot inherit a
    # neighbouring jurisdiction's district.
    DISTRICT_FILES = {
        "City of Richmond": ("richmond_council.geojson", "Richmond City Council", "Name",
                             lambda v: f"District {v}"),
        "Henrico County": ("henrico_magisterial.geojson", "Henrico supervisors",
                           "MAG_DIST_NAME", str.title),
        "Hanover County": ("hanover_magisterial.geojson", "Hanover supervisors",
                           "PROPDIST", str.title),
        "Goochland County": ("goochland_voting.geojson", "Goochland supervisors",
                             "NAME", str.title),
        "Chesterfield County": ("chesterfield_magisterial.geojson", "Chesterfield supervisors",
                                "MagDistName", str.title),
    }
    # dataset spellings that differ from the district's usual written name
    DISTRICT_DISPLAY = {"Cloverhill": "Clover Hill"}

    def ensure_boundaries():
        """Fetch district overlays if any are missing or invalid."""
        missing = [fname for _, (fname, _, _, _) in DISTRICT_FILES.items()
                   if not os.path.exists(os.path.join(BOUNDS_DIR, fname))]
        if missing:
            print("boundaries missing or incomplete, fetching ...")
            try:
                subprocess.run([sys.executable, os.path.join(HERE, "fetch_boundaries.py")],
                               check=True, cwd=HERE)
            except subprocess.CalledProcessError as exc:
                print(f"  boundary fetch failed: {exc}; districts will be unattributed")

    def load_district_polys():
        """Return {locality: [(district_name, [rings])]}."""
        out = {}
        for loc, (fname, _label, name_field, fmt) in DISTRICT_FILES.items():
            p = os.path.join(BOUNDS_DIR, fname)
            try:
                d = json.load(open(p))
            except (OSError, ValueError):
                continue
            polys = []
            for f in d.get("features", []):
                props = f.get("properties") or {}
                geom = f.get("geometry") or {}
                gtype = geom.get("type")
                coords = geom.get("coordinates")
                if not coords:
                    continue
                rings_raw = coords if gtype == "Polygon" else coords[0]
                rings = [[(pt[1], pt[0]) for pt in ring] for ring in rings_raw if len(ring) >= 4]
                val = props.get(name_field)
                if rings and val not in (None, ""):
                    nm = fmt(str(val))
                    polys.append((DISTRICT_DISPLAY.get(nm, nm), rings))
            out[loc] = polys
        return out

    def point_in_ring(lat, lon, ring):
        inside = False
        n = len(ring)
        j = n - 1
        for i in range(n):
            yi, xi = ring[i]
            yj, xj = ring[j]
            if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / (yj - yi) + xi):
                inside = not inside
            j = i
        return inside

    def district_for(lat, lon, locality, polys_by_loc):
        for nm, rings in polys_by_loc.get(locality, []):
            for ring in rings:
                if point_in_ring(lat, lon, ring):
                    return nm
        return None

    # ---- vulnerable road user + road owner ------------------------------------------
    # An incident counts as a VRU crash when a person outside a vehicle (on foot, on a
    # bike, on a motorcycle) was injured or killed. We only look at the injury/fatality
    # text plus the summary, so a car-vs-car crash that merely mentions a "bike rack"
    # does not qualify.
    VRU_RE = re.compile(
        r"\b(pedestrian|pedestrians|cyclist|cyclists|bicyclist|bicyclists|"
        r"bike|bicycle|e-?bike|motorcyclist|motorcyclists|motorcycle|motorcycles|"
        r"moped|scooter|walking|walked|jaywalk\w*|struck\s+while\s+crossing)\b", re.I)
    # Interstates and US-numbered highways are VDOT's to fix, not the locality's.
    INTERSTATE_RE = re.compile(r"\bI\s*[-–]?\s*\d{1,3}\b", re.I)
    US_ROUTE_RE = re.compile(
        r"\b(?:US|U\.S\.|United\s+States)\s*(?:Route|Highway|Hwy)?\s*[-–]?\s*(\d{1,3})\b", re.I)
    US_ROUTE_NUMBERS = {1, 17, 33, 50, 58, 60, 250, 301, 360, 460}
    US_NAMED = ("washington highway", "midlothian turnpike")
    # "Route 1" / "Route 250" style mentions resolve to a US route only when the number
    # is in the US set above (Route 288 is a state primary route, so it stays local).
    BARE_ROUTE_RE = re.compile(r"\bRoute\s+(\d{1,3})\b", re.I)
    # A highway named only as a landmark ("Nuckols Road at the I-295 overpass") is not the
    # road the crash happened on, so only the primary clause counts. Intersections keep
    # both sides, since VDOT co-owns the US-route approach.
    LANDMARK_SPLIT = re.compile(
        r"\b(?:at|near|in\s+the\s+area\s+of|just\s+(?:south|north|east|west)\s+of|"
        r"overpass|interchange)\b", re.I)

    def is_vru(x):
        # "at least one injured or killed party was outside a vehicle"
        if (x.get("inj_n") or 0) + (x.get("fatal_n") or 0) <= 0:
            return False
        text = " ".join(str(x.get(k) or "") for k in ("what", "injuries", "fatalities"))
        return bool(VRU_RE.search(text))

    def _on_highway(seg):
        if INTERSTATE_RE.search(seg):
            return True
        m = US_ROUTE_RE.search(seg)
        if m and int(m.group(1)) in US_ROUTE_NUMBERS:
            return True
        if any(n in seg.lower() for n in US_NAMED):
            return True
        m = BARE_ROUTE_RE.search(seg)
        return bool(m and int(m.group(1)) in US_ROUTE_NUMBERS)

    def road_owner(x):
        loc = str(x.get("location") or "")
        primary = LANDMARK_SPLIT.split(loc, maxsplit=1)[0]
        return "VDOT" if any(_on_highway(p) for p in primary.split("&")) else None

    ensure_boundaries()
    district_polys = load_district_polys()
    for x in incidents:
        x["district"] = (district_for(x["lat"], x["lon"], x["locality"], district_polys)
                         or "unattributed") if district_polys else None
        x["vru"] = is_vru(x)
        x["road_owner"] = road_owner(x)
    # Full roster per locality so the chart can show districts with zero reported
    # crashes instead of silently omitting them.
    district_catalog = {loc: sorted({nm for nm, _ in polys})
                        for loc, polys in district_polys.items()}

    os.makedirs(OUT_DIR, exist_ok=True)
    json.dump(cache, open(CACHE, "w"), indent=2)
    json.dump(incidents, open(os.path.join(OUT_DIR, "rva_crash_incidents.json"), "w"), indent=1)

    feats = [{"type": "Feature",
              "geometry": {"type": "Point", "coordinates": [x["lon"], x["lat"]]},
              "properties": {k: v for k, v in x.items() if k not in ("lat", "lon")}}
             for x in incidents]
    json.dump({"type": "FeatureCollection", "features": feats},
              open(os.path.join(OUT_DIR, "rva_crashes.geojson"), "w"), indent=1)

    tpl = open(TEMPLATE).read()
    html = tpl.replace("__DATA__", json.dumps(incidents, ensure_ascii=False))
    html = html.replace("__DISTRICTS__", json.dumps(district_catalog, ensure_ascii=False))
    html = html.replace("__COVERAGE__", coverage_label(incidents))
    open(os.path.join(OUT_DIR, "rva_crash_map.html"), "w").write(html)

    pre = sum(1 for x in incidents if x.get("pre_window"))
    print(f"incidents={len(incidents)} (window={len(incidents) - pre}, pre_window={pre}) "
          f"approx={sum(1 for x in incidents if x['approx'])} ungeocoded={missing}")
    print("by locality:", dict(Counter(x["locality"] for x in incidents)))
    print("by severity:", dict(Counter(x["severity"] for x in incidents)))
    if any(x.get("district") for x in incidents):
        print("by district:", dict(Counter(x["district"] for x in incidents if x.get("district"))))
    print(f"VRU (outside a vehicle): {sum(1 for x in incidents if x.get('vru'))}"
          f" | VDOT roads: {sum(1 for x in incidents if x.get('road_owner') == 'VDOT')}")
    print("outputs:", OUT_DIR)


if __name__ == "__main__":
    main()
