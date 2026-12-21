# GeoRAG-X Vijayawada — Verified WMS Service Catalogue

**Validation date:** 2026-12-21  
**Study area:** Vijayawada, Andhra Pradesh, India  
**ML raster extent (`EPSG:4326`):** `80.554896° E – 80.741656° E`, `16.415993° N – 16.596285° N` (`669 × 693`)  
**Factor / GIS extent (`EPSG:32644`):** `445500 – 475500 E`, `1812000 – 1848000 N` (`1200 × 1000`, `30 m`, approx. `80.49–80.77° E, 16.39–16.71° N`)

All external endpoints below were empirically tested with live HTTP `GetCapabilities` **and** `GetMap` requests covering the Vijayawada bounding box (`80.55,16.42,80.74,16.60`). Layers returning empty/watermark-only PNGs or ServiceException XML were **excluded** from active overlays.

---

## 1. Verified & Working External WMS Services

### A. ISRO / NRSC Bhuvan Vector WMS (`bhuvan-vec1`)
- **Base WMS URL:** `https://bhuvan-vec1.nrsc.gov.in/bhuvan/wms`
- **GetCapabilities:** `https://bhuvan-vec1.nrsc.gov.in/bhuvan/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities`
- **Status:** **Verified & Working** (6,678 total layers; served via `/api/proxy/wms` to avoid browser CORS issues)
- **CRS:** `EPSG:4326`, `EPSG:3857` | **Format:** `image/png` (`TRANSPARENT=TRUE`)
- **Attribution:** ISRO / NRSC Bhuvan (public viewing; attribution required)

| Exact Layer Name | Portal Group | Live `GetMap` Result | Data Date / Temporal |
|---|---|---|---|
| `sisdpv2:AP_Krishna_lulc_v2` | Land Use & Land Cover | **OK** — 48,472 B RGBA, 59 unique sampled colors | Static SIS-DP v2 (1:10K) |
| `tour:AP_VI_LUG` | Planning & Constraints | **OK** — 38,735 B RGBA, 91 unique sampled colors | Static urban guide |
| `tour:vijayawada_lulc` | (Catalog alternative) | **OK** — 35,723 B RGBA, 47 unique sampled colors | Static Vijayawada clip |
| `basemap:waterbody_DEM` | Water Bodies | **OK** — 19,541 B RGBA | Static baseline |
| `sdv:ap_slope` | (Catalog alternative) | **OK** — 14,501 B RGBA | Static AP slope |
| `sdv:krishna_slope` | Terrain & Elevation | **OK** — 12,288 B RGBA | Static Krishna slope |
| `hydrology:BDRN_4_Krishna` | Water Bodies | **OK** — 11,962 B RGBA | Static basin drainage |
| `sisdp:KrishnaRoads` | Roads & Transportation | **OK** — 9,644 B RGBA | Static SIS-DP roads |
| `basemap:admin_group_ntl` | Base Maps | **OK** — 9,461 B RGBA | Static admin boundaries |
| `cadastral:AP_Cad` | (Available, sparse) | **OK** — 4,588 B RGBA (only sparse lines/watermark) | Static |

### B. ISRO / NRSC Bhuvan Multi-Year LULC 1:250K (`bhuvan-ras2`)
- **Base WMS URL:** `https://bhuvan-ras2.nrsc.gov.in/cgi-bin/LULC250K.exe`
- **GetCapabilities:** `https://bhuvan-ras2.nrsc.gov.in/cgi-bin/LULC250K.exe?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities`
- **Status:** **Verified & Working** (22 multi-year layers from `LULC250K_0405` to `LULC250K_2425`)
- **CRS:** `EPSG:4326`, `EPSG:3857` | **Format:** `image/png` (note: server returns paletted PNG; 1:250K regional scale)
- **Year-mapped layers tested:**
  - 2015 → `LULC250K_1516` (**OK**, 11,411 B)
  - 2020 → `LULC250K_2021` (**OK**, 12,375 B)
  - 2025 → `LULC250K_2425` (**OK**, 14,204 B)

### C. EOX Maps — Sentinel-2 Cloudless Multi-Year & Overlays
- **Base WMS URL:** `https://tiles.maps.eox.at/wms`
- **GetCapabilities:** `https://tiles.maps.eox.at/wms?service=WMS&version=1.3.0&request=GetCapabilities`
- **Status:** **Verified & Working** (47 layers; public, CORS-friendly)
- **Attribution:** Sentinel-2 cloudless by EOX IT Services GmbH (modified Copernicus Sentinel data) / © OpenStreetMap contributors

| Exact Layer Name | Format | Live `GetMap` Result | Notes |
|---|---|---|---|
| `s2cloudless_3857` | `image/jpeg` | **OK** — 13,091 B | **2016** (closest S2 cloudless to 2015 — labeled explicitly!) |
| `s2cloudless-2020_3857` | `image/jpeg` | **OK** — 21,148 B | **2020** Sentinel-2 mosaic |
| `s2cloudless-2025_3857` | `image/jpeg` | **OK** — 23,259 B | **2025** Sentinel-2 mosaic |
| `hydrography_3857` | `image/png` | **OK** — 13,741 B RGBA | Transparent water overlay |
| `streets_3857` | `image/png` | **OK** — 36,369 B RGBA | Transparent street/label overlay |

### D. Terrestris Public OSM & Terrain WMS
- **Base WMS URL:** `https://ows.terrestris.de/osm/service`
- **GetCapabilities:** `https://ows.terrestris.de/osm/service?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities`
- **Status:** **Verified & Working** (`EPSG:3857`, `EPSG:4326`; public, CORS-friendly)
- **Attribution:** © OpenStreetMap contributors, WMS by terrestris

| Exact Layer Name | Transparent | Live `GetMap` Result |
|---|---|---|
| `OSM-WMS` | No | **OK** — 112,763 B RGB |
| `OSM-Overlay-WMS` | Yes | **OK** — 89,685 B RGBA |
| `SRTM30-Colored-Hillshade` | No | **OK** — 68,155 B RGB |

---

## 2. Tested Services Excluded / Unavailable / Not Suitable

| Service / Layer | Status | Evidence |
|---|---|---|
| `https://apsac.ap.gov.in/geoserver/wms` & `/ows` | **Not suitable for Vijayawada** | HTTP 200, 22 layers — **only default GeoServer sample layers** (`spearfish`, `tasmania`, `tiger-ny`, `sf:roads`, etc.). No AP layers publicly exposed on root workspace. |
| `apsac.ap.gov.in/geoserver/gatishakti`, `gatishakti1`, `Andhra-DistrictBnd`, `Andhra-MajorRiver`, `Andhra-River`, `Andhra-Reservoirs`, `Andhra-Tank` | **Unavailable (HTTP 404)** | Returned Tomcat 404 Not Found. |
| `https://bhuvan-vec2.nrsc.gov.in/bhuvan/wms` | **Unavailable (Timeout)** | Timed out (>18 s read timeout). |
| `http://india-wris.nrsc.gov.in/...` | **Unavailable (DNS failure)** | `getaddrinfo failed` — host did not resolve. |
| `https://services.terrascope.be/wms/v2` (ESA WorldCover) | **Unavailable (Connection closed)** | Remote end closed connection without response. |
| `https://ows.mundialis.de/services/service` | **Unavailable (HTTP 404)** | Returned HTTP 404. |
| Bhuvan `mmi:india_roads` | **Unavailable (ServiceException)** | Returned `application/vnd.ogc.se_xml` instead of image. |
| Bhuvan `tour:vijayawada_roads`, `tour:vijayawada_dblroad`, `tour:vijayawada_railway`, `tour:vijayawada_river`, `tour:vijayawada_waterways`, `hydrology:BDRN_16_EFRGodavariKrishna`, `cadastral:Krishna_Cad_sisdp_p2`, `sdv:AP_AIRPORTS` | **Empty / Watermark-only at test bbox** | Returned identical 4,588 B Bhuvan watermark tile (`uniq=7`, 64,408/65,536 transparent px). Excluded from active portal layers. |

---

## 3. Local GeoRAG-X WMS Service (`http://127.0.0.1:8000/wms`)

Supports **OGC WMS 1.3.0 & 1.1.1** (`GetCapabilities`, `GetMap`, `GetFeatureInfo` JSON, `GetLegendGraphic` PNG) in `EPSG:4326`, `EPSG:3857`, and `EPSG:32644`.

**Critical class-ID note:**
- **Track B Trained ML (`georag:lulc_2015/2020/2025`, `georag:boosted_lulc_*`):** `1=Built-up`, `2=Vegetation`, `3=Water`, `4=Open Land`, `255=NoData`.
- **Factor_Maps Reference (`georag:ref_lulc_2015/2020/2025`):** `1=Water`, `2=Trees/Forest`, `3=Cropland`, `4=Built-up`, `5=Grass/Shrub`, `6=Wetland`, `7=Bare Ground`, `255=NoData`.
- **Exported GeoServer/QGIS styles:** `portal/data/sld/*.sld` (OGC SLD 1.0).

---

## 4. Documented Gaps (No Fabricated Data)

- **Statutory APCRDA zoning / Master Plan parcels** (industrial, commercial, residential, green belt): no anonymous public WMS verified. Draft Perspective Plan 2050 PDF is archived in `GeoRAG_Vijayawada/documents/`.
- **Flood-prone areas & notified wetlands:** no anonymous public WMS verified.
- **Historical `road_distance_2015`, `road_distance_2020`, `water_distance_2020`, `water_distance_2025`:** not yet generated. Current OSM 2026 road distance is explicitly labeled `2026-12-14 (OSM)`.
- **Multi-year `NDVI 2020/2025`, `NDBI`, `NDWI`:** only Jan–Mar 2015 `ndvi.tif` exists in `Factor_Maps/`.
