#!/usr/bin/env python3
"""
Fetch district-boundary polygons for the RVA crash map overlay.

Sources (verified live 2026-12-01; each emits GeoJSON with f=geojson&outSR=4326):

    Richmond  Council Districts        -> output/boundaries/richmond_council.geojson
    Henrico   Magisterial Districts    -> output/boundaries/henrico_magisterial.geojson
    Hanover   Magisterial Districts    -> output/boundaries/hanover_magisterial.geojson
    Goochland Voting Districts (cur.)  -> output/boundaries/goochland_voting.geojson
    Chesterfield MagisterialDistrict   -> output/boundaries/chesterfield_magisterial.geojson

Geometry is simplified server-side (maxAllowableOffset=0.00009, ~10 m) so the
combined payload is ~230 KB instead of ~7.5 MB raw.

Run:
    python3 fetch_boundaries.py          # fetch + write all five files
    python3 fetch_boundaries.py --check  # verify existing files are valid GeoJSON
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

import rva_paths as paths

UA = {"User-Agent": "RVA-Crash-Tracker/1.0 (district-boundary overlay)"}
SIMPLIFY = "0.00009"  # ~10 m; keeps detail, drops multi-MB payloads

# endpoint -> output file
SOURCES = {
    "richmond_council": (
        "https://services1.arcgis.com/k3vhq11XkBNeeOfM/arcgis/rest/services/"
        "CouncilDistricts/FeatureServer/0/query",
        "richmond_council.geojson",
    ),
    "henrico_magisterial": (
        "https://portal.henrico.gov/mapping/rest/services/Layers/"
        "Magisterial_Districts_2021/MapServer/0/query",
        "henrico_magisterial.geojson",
    ),
    "hanover_magisterial": (
        "https://services2.arcgis.com/sKZWgJlU6SekCzQV/arcgis/rest/services/"
        "Magisterial_Districts/FeatureServer/0/query",
        "hanover_magisterial.geojson",
    ),
    "goochland_voting": (
        "https://gis.co.goochland.va.us/arcgis/rest/services/Goochland/"
        "MapServer/89/query",
        "goochland_voting.geojson",
    ),
    "chesterfield_magisterial": (
        "https://services3.arcgis.com/TsynfzBSE6sXfoLq/ArcGIS/rest/services/"
        "Administrative_ProdA/FeatureServer/9/query",
        "chesterfield_magisterial.geojson",
    ),
}

QUERY = {
    "where": "1=1",
    "outFields": "*",
    "outSR": "4326",
    "f": "geojson",
    "resultRecordCount": "1000",
    "maxAllowableOffset": SIMPLIFY,
}


def fetch(url):
    q = urllib.parse.urlencode(QUERY)
    req = urllib.request.Request(url + "?" + q, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read().decode())
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"boundary fetch failed for {url}: {exc}")


def main():
    out_dir = os.path.join(paths.OUTPUT_DIR, "boundaries")
    os.makedirs(out_dir, exist_ok=True)

    if "--check" in sys.argv:
        ok = True
        for name, (_, fname) in SOURCES.items():
            p = os.path.join(out_dir, fname)
            try:
                d = json.load(open(p))
                n = len(d.get("features", []))
                print(f"{name:22s} {fname}: valid GeoJSON, {n} features")
            except (OSError, ValueError) as exc:
                ok = False
                print(f"{name:22s} {fname}: INVALID - {exc}")
        return 0 if ok else 1

    total = 0
    for name, (url, fname) in SOURCES.items():
        print(f"fetching {name} ...")
        d = fetch(url)
        feats = d.get("features", [])
        n = len(feats)
        total += n
        p = os.path.join(out_dir, fname)
        with open(p, "w") as f:
            json.dump(d, f)
        print(f"  wrote {p}  ({n} features)")
    print(f"total {total} district polygons -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
