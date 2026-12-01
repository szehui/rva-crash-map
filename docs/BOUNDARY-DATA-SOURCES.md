# Boundary overlay data sources

District boundaries for the map overlay: Richmond City Council districts and the
Board of Supervisors (magisterial) districts of Henrico, Hanover, Goochland and
Chesterfield.

All endpoints below were probed on 2026-12-01: each returns
`esriGeometryPolygon` and a valid GeoJSON `FeatureCollection` via
`.../query?where=1=1&outFields=*&outSR=4326&f=geojson`, with the feature counts
shown. These are live ArcGIS REST services, so no shapefile reprojection step is
needed — request `f=geojson` and you get WGS84 directly.

## Primary sources (per jurisdiction, authoritative)

| Jurisdiction | Dataset | REST endpoint (feature layer) | Polys | Key attribute |
|---|---|---|---|---|
| City of Richmond | Council Districts | `https://services1.arcgis.com/k3vhq11XkBNeeOfM/arcgis/rest/services/CouncilDistricts/FeatureServer/0` | 9 | `Name` = "1".."9" |
| Henrico County | Magisterial Districts 2021 | `https://portal.henrico.gov/mapping/rest/services/Layers/Magisterial_Districts_2021/MapServer/0` | 5 | `MAG_DIST_NAME` |
| Hanover County | Magisterial Districts | `https://services2.arcgis.com/sKZWgJlU6SekCzQV/arcgis/rest/services/Magisterial_Districts/FeatureServer/0` | 7 | `PROPDIST` |
| Goochland County | Voting Districts – Current (layer 89) | `https://gis.co.goochland.va.us/arcgis/rest/services/Goochland/MapServer/89` | 5 | `NAME` / `DISTRICT` |
| Chesterfield County | MagisterialDistrict (layer 9) | `https://services3.arcgis.com/TsynfzBSE6sXfoLq/ArcGIS/rest/services/Administrative_ProdA/FeatureServer/9` | 5 | `MagDistName` |

District names returned:

- **Richmond (9):** 1–9 (layer carries only the district number in `Name`; no member name)
- **Henrico (5):** Tuckahoe, Three Chopt, Brookland, Fairfield, Varina
- **Hanover (7):** South Anna, Beaverdam, Ashland, Chickahominy, Mechanicsville, Henry, Cold Harbor
- **Goochland (5):** Hadensville/Fife, Sandy Hook/Three Square, Beaverdam/Randolph, Shallow Well/Centerville/West Creek, Manakin/Blair
- **Chesterfield (5):** Bermuda, Clover Hill, Dale, Matoaca, Midlothian

### Source notes

- **Goochland:** the layer literally named `Magisterial Districts - 2010` (layer 87)
  is stale. Use `Voting Districts - Current` (layer 89) — Goochland's voting
  districts *are* its five magisterial/BOS districts. It also carries population
  and demographic columns if the map ever needs them.
- **Henrico:** the 2021 layer is the post-redistricting boundary (adopted 2021,
  effective with the 2023 cycle). Older 2011 layers exist on the same server —
  do not use them.
- **Hanover:** the Ashland magisterial district surrounds but does not include the
  incorporated Town of Ashland, which has its own government. Expect a visible
  hole/overlap there; that is correct, not a data error.
- **Richmond:** `richmondvagis` is the city GIS office owner — this is the official
  layer behind the Richmond GeoHub "Council Districts" dataset
  (`f587112592d04c4b857bddb10046ce26`).

## Uniform fallback: Virginia Department of Elections

One ZIP per locality, same schema across all five, statutory source
(§24.2-103.1(B)), and it also contains precinct, school board, state house/senate
and congressional layers:

```
https://www.elections.virginia.gov/media/redistricting/gis/-zip-files/RICHMOND_CITY.zip
https://www.elections.virginia.gov/media/redistricting/gis/-zip-files/HENRICO_COUNTY.zip
https://www.elections.virginia.gov/media/redistricting/gis/-zip-files/HANOVER_COUNTY.zip
https://www.elections.virginia.gov/media/redistricting/gis/-zip-files/GOOCHLAND_COUNTY.zip
https://www.elections.virginia.gov/media/redistricting/gis/-zip-files/CHESTERFIELD_COUNTY.zip
```

All five return HTTP 200 (335 KB – 1.3 MB each, last modified 2026-09-04).
Tradeoff: shapefiles need download + reprojection (they are in VA State Plane
South, EPSG:3968) before they become Leaflet-friendly GeoJSON. Use this path when
you want a single reproducible snapshot or offline builds; use the REST services
for always-current data.

There is **no** single statewide magisterial-district feature layer (VGIN
publishes imagery, parcels, roads, address points — not election districts at
that level). Per-locality is the only route.

## Build notes for the overlay

Implemented in `tracker/scripts/fetch_boundaries.py` (writes
`output/boundaries/*.geojson`) and rendered by `map_template.html` on a dedicated
`districts` pane (zIndex 350, under the marker clusters); `publish_map.sh` copies
the files to the Pages root and only re-fetches when they are missing or invalid.

1. **Fetch as GeoJSON, already in WGS84:**
   `.../query?where=1=1&outFields=*&outSR=4326&f=geojson`
2. **Simplify — this is not optional.** Raw geometry for all five is **7.5 MB**
   (Henrico alone is 3.3 MB). With `maxAllowableOffset=0.00009` (~10 m) the whole
   set is **228 KB**; at `0.00045` (~50 m) it is 88 KB. At the zoom levels this
   map uses, 10 m is visually indistinguishable from raw.

   | Jurisdiction | Full | ~10 m | ~50 m |
   |---|---|---|---|
   | Richmond | 456 K | 26 K | 13 K |
   | Henrico | 3307 K | 48 K | 15 K |
   | Hanover | 919 K | 62 K | 24 K |
   | Goochland | 1406 K | 38 K | 15 K |
   | Chesterfield | 1376 K | 54 K | 21 K |
   | **Total** | **7464 K** | **228 K** | **88 K** |

3. **Ship as separate files, not inline.** `map_template.html` inlines the
   incident array as `const INC = __DATA__`. Do not append polygons to that
   string — write `boundaries/<locality>.geojson` next to `index.html` and
   `fetch()` them, or the page weight and build time both balloon.
4. **Layer ordering:** add the polygons on a dedicated pane below the marker
   cluster pane so districts never swallow pins:
   `map.createPane('districts'); map.getPane('districts').style.zIndex = 350;`
5. **Refresh cadence:** boundaries change only on redistricting (roughly
   decennial, plus mid-cycle court/board revisions), so a quarterly or annual
   re-pull is plenty — no need to put it in the nightly pipeline.
6. **Optional, if you want names instead of just geometry:** Richmond's layer has
   only district numbers. A small static table (district → councilmember) would
   make the popups useful; the other four layers already carry district names.
