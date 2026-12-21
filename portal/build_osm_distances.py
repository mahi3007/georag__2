"""Fast low-RAM builder for 30 m EPSG:32644 historical road & water distance GeoTIFFs.

Uses pyosmium's pure C++ FileProcessor + disk-backed sparse_file_array index +
C++ EntityFilter/KeyFilter so Python never receives irrelevant node callbacks.

Methodology (matches GeoRAG_Vijayawada/gis/README.txt):
  - Reference grid: Factor_Maps (EPSG:32644, 30 m, 1200 rows x 1000 cols,
    bounds [445500, 1812000, 475500, 1848000]).
  - Expanded 6 km source buffer: [439500, 1806000, 481500, 1854000] (1600 x 1400).
  - Features clipped to buffered Vijayawada lon/lat [80.42, 16.32, 80.84, 16.78],
    projected to EPSG:32644, rasterized with all_touched=True, transformed via
    scipy.ndimage.distance_transform_edt * 30.0, cropped to 1200 x 1000.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import List

import numpy as np
import osmium
import rasterio
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy.ndimage import distance_transform_edt
from shapely.geometry import LineString, Polygon

PORTAL_DIR = Path(__file__).resolve().parent
OUT_DIR = PORTAL_DIR / "data" / "factors"
TMP_DIR = PORTAL_DIR / "data" / "osm_tmp"

CRS = "EPSG:32644"
RES = 30.0
XMIN, YMIN, XMAX, YMAX = 445500.0, 1812000.0, 475500.0, 1848000.0
BUF = 6000.0
B_XMIN, B_YMIN, B_XMAX, B_YMAX = XMIN - BUF, YMIN - BUF, XMAX + BUF, YMAX + BUF
B_WIDTH = int((B_XMAX - B_XMIN) / RES)   # 1400
B_HEIGHT = int((B_YMAX - B_YMIN) / RES)  # 1600
CLIP_PAD = int(BUF / RES)                # 200 px
AOI_WIDTH = int((XMAX - XMIN) / RES)     # 1000
AOI_HEIGHT = int((YMAX - YMIN) / RES)    # 1200

LON_MIN, LAT_MIN, LON_MAX, LAT_MAX = 80.42, 16.32, 80.84, 16.78

MOTOR_HIGHWAYS = {
    "motorway", "motorway_link",
    "trunk", "trunk_link",
    "primary", "primary_link",
    "secondary", "secondary_link",
    "tertiary", "tertiary_link",
    "unclassified", "residential", "living_street", "service",
}
WATERWAYS = {"river", "stream", "canal", "drain", "ditch"}


def write_distance_tif(path: Path, geoms: List[object]) -> dict:
    b_tf = from_origin(B_XMIN, B_YMAX, RES, RES)
    mask = rasterize(
        [(g, 1) for g in geoms],
        out_shape=(B_HEIGHT, B_WIDTH),
        transform=b_tf,
        fill=0,
        dtype="uint8",
        all_touched=True,
    )
    if mask.sum() == 0:
        raise RuntimeError(f"No features rasterized for {path.name}!")
    dist_buf = distance_transform_edt(mask == 0).astype(np.float32) * np.float32(RES)
    aoi = dist_buf[CLIP_PAD:CLIP_PAD + AOI_HEIGHT, CLIP_PAD:CLIP_PAD + AOI_WIDTH]
    aoi_tf = from_origin(XMIN, YMAX, RES, RES)

    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path, "w", driver="GTiff", height=AOI_HEIGHT, width=AOI_WIDTH,
        count=1, dtype="float32", crs=CRS, transform=aoi_tf,
        nodata=-9999.0, compress="deflate", tiled=True,
    ) as dst:
        dst.write(aoi, 1)
        dst.set_band_description(1, f"Euclidean distance (m) — {path.stem}")

    return {
        "file": path.name,
        "features": len(geoms),
        "rasterized_px_buffered": int(mask.sum()),
        "aoi_shape": [AOI_HEIGHT, AOI_WIDTH],
        "min_m": round(float(aoi.min()), 2),
        "max_m": round(float(aoi.max()), 2),
        "mean_m": round(float(aoi.mean()), 2),
    }


def process_year(year: int, pbf_path: Path) -> dict:
    t0 = time.time()
    cache_path = TMP_DIR / f"idx-{year}.cache"
    if cache_path.exists():
        cache_path.unlink()

    print(f"[{year}] Starting C++ FileProcessor on {pbf_path.name} ({pbf_path.stat().st_size/1e6:.1f} MB)...", flush=True)
    tr = Transformer.from_crs("EPSG:4326", CRS, always_xy=True)
    roads: List[LineString] = []
    water_geoms: List[object] = []
    n_polys = 0
    seen = 0

    try:
        fp = (
            osmium.FileProcessor(str(pbf_path))
            .with_locations(storage=f"sparse_file_array,{cache_path}")
            .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
            .with_filter(osmium.filter.KeyFilter("highway", "waterway", "natural", "landuse", "water"))
        )
        for obj in fp:
            seen += 1
            if seen % 500_000 == 0:
                print(
                    f"[{year}] ...{seen:,} tagged ways scanned in {time.time()-t0:.1f}s "
                    f"(VJ hits: roads={len(roads):,}, water={len(water_geoms):,})",
                    flush=True,
                )
            tags = obj.tags
            hw = tags.get("highway")
            ww = tags.get("waterway")
            nat = tags.get("natural")
            lu = tags.get("landuse")
            wt = tags.get("water")
            is_road = hw in MOTOR_HIGHWAYS
            is_ww = ww in WATERWAYS
            is_water_poly = (nat == "water" or lu == "reservoir" or wt is not None or ww in ("riverbank", "canal", "dock"))
            if not (is_road or is_ww or is_water_poly):
                continue

            # Fast first-node check & full coordinate extraction
            coords = []
            has_in = False
            for n in obj.nodes:
                loc = n.location
                if not loc.valid():
                    continue
                lon, lat = loc.lon, loc.lat
                if LON_MIN <= lon <= LON_MAX and LAT_MIN <= lat <= LAT_MAX:
                    has_in = True
                coords.append((lon, lat))
            if not has_in or len(coords) < 2:
                continue

            xs, ys = tr.transform([c[0] for c in coords], [c[1] for c in coords])
            pcoords = list(zip(xs, ys))
            if is_road:
                roads.append(LineString(pcoords))
            if is_ww:
                water_geoms.append(LineString(pcoords))
            if is_water_poly:
                if len(pcoords) >= 4 and (obj.nodes[0].ref == obj.nodes[-1].ref or pcoords[0] == pcoords[-1]):
                    poly = Polygon(pcoords)
                    if not poly.is_valid:
                        poly = poly.buffer(0)
                    if not poly.is_empty:
                        water_geoms.append(poly)
                        n_polys += 1
                else:
                    water_geoms.append(LineString(pcoords))
    finally:
        if cache_path.exists():
            try:
                cache_path.unlink()
            except OSError:
                pass

    dt = time.time() - t0
    print(f"[{year}] Scan complete in {dt:.1f}s -> scanned={seen:,} ways, VJ roads={len(roads):,}, water={len(water_geoms):,} (polys={n_polys:,})", flush=True)

    road_meta = write_distance_tif(OUT_DIR / f"road_distance_{year}.tif", roads)
    water_meta = write_distance_tif(OUT_DIR / f"water_distance_{year}.tif", water_geoms)
    print(f"[{year}] Saved road_distance_{year}.tif -> {road_meta}", flush=True)
    print(f"[{year}] Saved water_distance_{year}.tif -> {water_meta}", flush=True)
    return {"year": year, "scan_seconds": round(dt, 1), "roads": road_meta, "water": water_meta}


def main() -> None:
    targets = []
    for y in (2020, 2025):
        p = TMP_DIR / f"india-{y}.osm.pbf"
        if p.exists():
            targets.append((y, p))
        else:
            print(f"[SKIP] Missing {p}", flush=True)
    if not targets:
        raise SystemExit("No PBF files found in portal/data/osm_tmp/")

    results = [process_year(y, p) for y, p in targets]
    meta_path = OUT_DIR / "osm_distance_metadata.json"
    meta_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"ALL DONE -> {meta_path}", flush=True)


if __name__ == "__main__":
    main()
