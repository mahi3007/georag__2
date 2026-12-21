"""Prepare local GeoRAG-X GeoTIFF layers, derived change rasters, and SLD styles.

Does NOT modify any original file in results/, Factor_Maps/, GeoRAG_Vijayawada/,
src/, or models/. All extracted and derived outputs go into portal/data/.

Class ID schemas (kept strictly separate!):
  - track_b_hybrid (results/*.zip):
      1=Built-up, 2=Vegetation, 3=Water, 4=Open Land, 255=NoData
  - factor_lulc_ref (Factor_Maps/ & GeoRAG_Vijayawada/gis/rasters/):
      1=Water, 2=Trees/Forest, 3=Cropland, 4=Built-up,
      5=Grass/Shrub, 6=Wetland, 7=Bare ground, 8=Snow/Ice, 255=NoData
"""
from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import rasterio
from pyproj import CRS, Transformer
from rasterio.warp import Resampling, calculate_default_transform, reproject

ROOT = Path(__file__).resolve().parents[1]
PORTAL_DIR = Path(__file__).resolve().parent
DATA_DIR = PORTAL_DIR / "data"
ML_DIR = DATA_DIR / "ml"
SLD_DIR = DATA_DIR / "sld"

ZIP_TEMPORAL = ROOT / "results" / "GeoRAG_X_Temporal_Hybrid_Results.zip"
ZIP_ABLATIONS = ROOT / "results" / "GeoRAG_X_Member2_With_Ablations.zip"

TRACK_B_COLORS = {
    1: ("#d62728", "Built-up"),
    2: ("#2ca02c", "Vegetation"),
    3: ("#1f77b4", "Water"),
    4: ("#bcbd22", "Open Land"),
}

CHANGE_COLORS = {
    0: ("#d9d9d9", "Unchanged"),
    21: ("#e31a1c", "Vegetation -> Built-up"),
    41: ("#fb9a99", "Open Land -> Built-up"),
    31: ("#ff7f00", "Water -> Built-up"),
    12: ("#33a02c", "Built-up -> Vegetation"),
    13: ("#1f78b4", "Built-up -> Water"),
    14: ("#b2df8a", "Built-up -> Open Land"),
    23: ("#38a8ff", "Vegetation -> Water"),
    24: ("#fdbf6f", "Vegetation -> Open Land"),
    32: ("#20b2aa", "Water -> Vegetation"),
    34: ("#cab2d6", "Water -> Open Land"),
    42: ("#66c2a5", "Open Land -> Vegetation"),
    43: ("#6a3d9a", "Open Land -> Water"),
}

URBAN_EXP_COLORS = {
    1: ("#e31a1c", "New Built-up (2015 -> 2025)"),
}

VEG_LOSS_COLORS = {
    1: ("#ff7f00", "Vegetation Loss (2015 -> 2025)"),
}

FACTOR_LULC_COLORS = {
    1: ("#1f77b4", "Water"),
    2: ("#1b7837", "Trees / Forest"),
    3: ("#e6d85c", "Cropland"),
    4: ("#d62728", "Built-up"),
    5: ("#9ecae1", "Grass / Shrub / Rangeland"),
    6: ("#41ab5d", "Wetland / Flooded Vegetation"),
    7: ("#b8860b", "Bare Ground"),
    8: ("#ffffff", "Snow / Ice"),
}

FLAG_COLORS = {
    1: ("#ff4d4f", "Review Flag Active"),
}


def extract_needed(zip_path: Path, mappings: Dict[str, Path]) -> None:
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member, dest in mappings.items():
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(dest, "wb") as dst:
                dst.write(src.read())


def raster_meta(path: Path) -> Dict[str, object]:
    with rasterio.open(path) as ds:
        b = ds.bounds
        crs_str = ds.crs.to_string() if ds.crs else None
        bounds_4326 = None
        if ds.crs:
            tr = Transformer.from_crs(ds.crs, "EPSG:4326", always_xy=True)
            xs = [b.left, b.right, b.left, b.right]
            ys = [b.bottom, b.bottom, b.top, b.top]
            lons, lats = tr.transform(xs, ys)
            bounds_4326 = [min(lons), min(lats), max(lons), max(lats)]
        arr = ds.read(1)
        unique_vals = None
        if np.issubdtype(arr.dtype, np.integer):
            u = np.unique(arr)
            if len(u) <= 30:
                unique_vals = [int(v) for v in u]
        return {
            "path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "crs": crs_str,
            "is_projected": bool(CRS.from_user_input(crs_str).is_projected) if crs_str else False,
            "shape": [int(ds.height), int(ds.width)],
            "res": [float(abs(ds.transform.a)), float(abs(ds.transform.e))],
            "bounds": [float(b.left), float(b.bottom), float(b.right), float(b.top)],
            "bounds_epsg4326": [round(float(x), 6) for x in bounds_4326] if bounds_4326 else None,
            "dtype": str(ds.dtypes[0]),
            "nodata": None if ds.nodata is None else float(ds.nodata),
            "unique_values": unique_vals,
        }


def write_categorical_tif(path: Path, arr: np.ndarray, profile: dict, desc: str) -> None:
    prof = dict(profile)
    prof.update(driver="GTiff", count=1, dtype="uint8", nodata=255, compress="deflate", tiled=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(arr.astype(np.uint8), 1)
        dst.set_band_description(1, desc)


def compute_change_layers(model_dir: Path, years: Tuple[int, int, int] = (2015, 2020, 2025)) -> Dict[str, object]:
    arrays: Dict[int, np.ndarray] = {}
    profile = None
    for y in years:
        with rasterio.open(model_dir / f"lulc_{y}.tif") as ds:
            arrays[y] = ds.read(1)
            if profile is None:
                profile = ds.profile
            else:
                assert ds.crs == profile["crs"]
                assert ds.transform == profile["transform"]
                assert ds.shape == (profile["height"], profile["width"])

    valid_all = np.isin(arrays[years[0]], [1, 2, 3, 4])
    for y in years[1:]:
        valid_all &= np.isin(arrays[y], [1, 2, 3, 4])

    # Transition layers: 0 for persistence (from==to), from*10+to for change, 255 for NoData
    transition_stats: Dict[str, Dict[str, int]] = {}
    for a, b in ((2015, 2020), (2020, 2025), (2015, 2025)):
        va = arrays[a]
        vb = arrays[b]
        valid = valid_all  # shared valid coverage matches transition_areas.csv
        out = np.full(va.shape, 255, dtype=np.uint8)
        same = valid & (va == vb)
        chg = valid & (va != vb)
        out[same] = 0
        out[chg] = (va[chg].astype(np.uint16) * 10 + vb[chg].astype(np.uint16)).astype(np.uint8)
        out_path = model_dir / f"change_{a}_{b}.tif"
        write_categorical_tif(out_path, out, profile, f"Transition {a}->{b} (0=unchanged, from*10+to, 255=NoData)")
        stats = {}
        for f_c in (1, 2, 3, 4):
            for t_c in (1, 2, 3, 4):
                stats[f"{f_c}{t_c}"] = int((valid & (va == f_c) & (vb == t_c)).sum())
        transition_stats[f"{a}_{b}"] = stats

    # Binary Urban Expansion 2015->2025 (non-Built-up -> Built-up [1], else 255 transparent)
    a15, a25 = arrays[2015], arrays[2025]
    urb = np.full(a15.shape, 255, dtype=np.uint8)
    urb_mask = valid_all & (a15 != 1) & (a25 == 1)
    urb[urb_mask] = 1
    write_categorical_tif(
        model_dir / "urban_expansion_2015_2025.tif",
        urb,
        profile,
        "New Built-up 2015->2025 (1=expansion, 255=other/NoData)",
    )

    # Binary Vegetation Loss 2015->2025 (Vegetation [2] -> non-Vegetation, else 255 transparent)
    veg = np.full(a15.shape, 255, dtype=np.uint8)
    veg_mask = valid_all & (a15 == 2) & (a25 != 2)
    veg[veg_mask] = 1
    write_categorical_tif(
        model_dir / "vegetation_loss_2015_2025.tif",
        veg,
        profile,
        "Vegetation loss 2015->2025 (1=loss, 255=other/NoData)",
    )

    # Cross-check against transition_areas.csv using the exact EPSG:32644 30 m reprojection from train_map.py
    utm_stats: Dict[str, Dict[str, int]] = {}
    with rasterio.open(model_dir / "lulc_2015.tif") as ref_ds:
        west, south, east, north = ref_ds.bounds
        dst_tf, dst_w, dst_h = calculate_default_transform(
            ref_ds.crs, "EPSG:32644", ref_ds.width, ref_ds.height, west, south, east, north, resolution=30
        )
        raw_stack = np.stack([arrays[y] for y in years], axis=0)
        common = np.all(np.isin(raw_stack, [1, 2, 3, 4]), axis=0)
        aligned = []
        for idx, y in enumerate(years):
            grid = np.full((dst_h, dst_w), 255, dtype=np.uint8)
            reproject(
                np.where(common, arrays[y], 255).astype(np.uint8),
                grid,
                src_transform=ref_ds.transform,
                src_crs=ref_ds.crs,
                src_nodata=255,
                dst_transform=dst_tf,
                dst_crs="EPSG:32644",
                dst_nodata=255,
                resampling=Resampling.nearest,
            )
            aligned.append(grid)
        utm_valid = np.all(np.stack(aligned) != 255, axis=0)
        for i_idx, j_idx in ((0, 1), (1, 2), (0, 2)):
            key = f"{years[i_idx]}_{years[j_idx]}"
            st = {}
            bf, af = aligned[i_idx][utm_valid], aligned[j_idx][utm_valid]
            for f_c in (1, 2, 3, 4):
                for t_c in (1, 2, 3, 4):
                    st[f"{f_c}{t_c}"] = int(np.count_nonzero((bf == f_c) & (af == t_c)))
            utm_stats[key] = st

    csv_path = model_dir / "transition_areas.csv"
    mismatch_count = 0
    checked_rows = 0
    if csv_path.exists():
        with open(csv_path, "r", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                key = f"{row['from_year']}_{row['to_year']}"
                code = row["transition"]
                expected = int(row["pixels"])
                actual = utm_stats.get(key, {}).get(code, -1)
                checked_rows += 1
                if actual != expected:
                    mismatch_count += 1

    # Metric pixel area (0.0009 km2 at 30m UTM)
    px_area_km2 = 0.0009
    utm_urb_exp = int(np.count_nonzero((aligned[0][utm_valid] != 1) & (aligned[2][utm_valid] == 1)))
    utm_veg_loss = int(np.count_nonzero((aligned[0][utm_valid] == 2) & (aligned[2][utm_valid] != 2)))
    return {
        "shared_valid_pixels_utm30m": int(utm_valid.sum()),
        "urban_expansion_2015_2025_px": utm_urb_exp,
        "urban_expansion_2015_2025_km2": round(utm_urb_exp * px_area_km2, 4),
        "vegetation_loss_2015_2025_px": utm_veg_loss,
        "vegetation_loss_2015_2025_km2": round(utm_veg_loss * px_area_km2, 4),
        "veg_to_urban_2015_2025_px": utm_stats["2015_2025"]["21"],
        "veg_to_urban_2015_2025_km2": round(utm_stats["2015_2025"]["21"] * px_area_km2, 4),
        "transition_csv_checked_rows": checked_rows,
        "transition_csv_mismatches": mismatch_count,
    }


def write_sld_values(path: Path, name: str, title: str, color_map: Dict[int, Tuple[str, str]]) -> None:
    entries = "\n".join(
        f'              <ColorMapEntry color="{hx}" quantity="{q}" label="{lbl}" opacity="1.0"/>'
        for q, (hx, lbl) in sorted(color_map.items())
    )
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0"
  xmlns="http://www.opengis.net/sld"
  xmlns:ogc="http://www.opengis.net/ogc"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <NamedLayer>
    <Name>{name}</Name>
    <UserStyle>
      <Title>{title}</Title>
      <FeatureTypeStyle>
        <Rule>
          <RasterSymbolizer>
            <ColorMap type="values">
{entries}
              <ColorMapEntry color="#000000" quantity="255" label="NoData" opacity="0.0"/>
            </ColorMap>
          </RasterSymbolizer>
        </Rule>
      </FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(xml, encoding="utf-8")


def write_sld_ramp(path: Path, name: str, title: str, stops: List[Tuple[float, str, str]]) -> None:
    entries = "\n".join(
        f'              <ColorMapEntry color="{hx}" quantity="{q}" label="{lbl}" opacity="1.0"/>'
        for q, hx, lbl in stops
    )
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0"
  xmlns="http://www.opengis.net/sld"
  xmlns:ogc="http://www.opengis.net/ogc">
  <NamedLayer>
    <Name>{name}</Name>
    <UserStyle>
      <Title>{title}</Title>
      <FeatureTypeStyle>
        <Rule>
          <RasterSymbolizer>
            <ColorMap type="ramp">
{entries}
            </ColorMap>
          </RasterSymbolizer>
        </Rule>
      </FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(xml, encoding="utf-8")


def main() -> None:
    # 1. Extract primary temporal_residual_hybrid outputs
    th_dir = ML_DIR / "temporal_residual_hybrid"
    extract_needed(
        ZIP_TEMPORAL,
        {
            "results/temporal_residual_hybrid/lulc_2015.tif": th_dir / "lulc_2015.tif",
            "results/temporal_residual_hybrid/lulc_2020.tif": th_dir / "lulc_2020.tif",
            "results/temporal_residual_hybrid/lulc_2025.tif": th_dir / "lulc_2025.tif",
            "results/temporal_residual_hybrid/per_class.csv": th_dir / "per_class.csv",
            "results/temporal_residual_hybrid/transition_areas.csv": th_dir / "transition_areas.csv",
            "results/temporal_residual_hybrid/urban_growth_summary.csv": th_dir / "urban_growth_summary.csv",
            "results/comparison.csv": ML_DIR / "comparison.csv",
            "results/paired_accuracy_interval.csv": ML_DIR / "paired_accuracy_interval.csv",
        },
    )

    # 2. Extract comparison boosted_spatial_hybrid maps
    bs_dir = ML_DIR / "boosted_spatial_hybrid"
    extract_needed(
        ZIP_ABLATIONS,
        {
            "results/boosted_spatial_hybrid/lulc_2015.tif": bs_dir / "lulc_2015.tif",
            "results/boosted_spatial_hybrid/lulc_2020.tif": bs_dir / "lulc_2020.tif",
            "results/boosted_spatial_hybrid/lulc_2025.tif": bs_dir / "lulc_2025.tif",
            "results/boosted_spatial_hybrid/transition_areas.csv": bs_dir / "transition_areas.csv",
            "results/boosted_spatial_hybrid/urban_growth_summary.csv": bs_dir / "urban_growth_summary.csv",
            "results/final_model_results.csv": ML_DIR / "final_model_results.csv",
        },
    )

    # 3. Compute derived change maps for both models and validate vs CSV
    th_check = compute_change_layers(th_dir)
    bs_check = compute_change_layers(bs_dir)

    # 4. Write OGC SLD 1.0 styles (drop-in for GeoServer & QGIS)
    write_sld_values(SLD_DIR / "lulc_track_b.sld", "georag:lulc_track_b", "GeoRAG-X ML LULC (Track B)", TRACK_B_COLORS)
    write_sld_values(SLD_DIR / "lulc_change.sld", "georag:lulc_change", "GeoRAG-X LULC Transitions", CHANGE_COLORS)
    write_sld_values(SLD_DIR / "urban_expansion.sld", "georag:urban_expansion", "New Built-up 2015-2025", URBAN_EXP_COLORS)
    write_sld_values(SLD_DIR / "vegetation_loss.sld", "georag:vegetation_loss", "Vegetation Loss 2015-2025", VEG_LOSS_COLORS)
    write_sld_values(SLD_DIR / "lulc_factor_ref.sld", "georag:lulc_factor_ref", "Reference LULC (GLC/Esri 7-class)", FACTOR_LULC_COLORS)
    write_sld_values(SLD_DIR / "constraint_flag.sld", "georag:constraint_flag", "Screening Constraint Flag", FLAG_COLORS)
    write_sld_ramp(
        SLD_DIR / "ndvi.sld",
        "georag:ndvi",
        "NDVI (Jan-Mar 2015 Landsat 8)",
        [(-0.3, "#1f78b4", "Water (-0.3)"), (0.0, "#d73027", "Built/Bare (0.0)"), (0.25, "#fee08b", "Sparse (0.25)"), (0.5, "#66bd63", "Moderate (0.5)"), (0.85, "#006837", "Dense (0.85)")],
    )
    write_sld_ramp(
        SLD_DIR / "elevation.sld",
        "georag:elevation",
        "SRTM Elevation (m)",
        [(0, "#2b83ba", "0 m"), (25, "#abdda4", "25 m"), (60, "#ffffbf", "60 m"), (150, "#fdae61", "150 m"), (350, "#d7191c", "350+ m")],
    )
    write_sld_ramp(
        SLD_DIR / "slope.sld",
        "georag:slope",
        "Slope (degrees)",
        [(0, "#f7fbff", "0 deg"), (5, "#c6dbef", "5 deg"), (15, "#fd8d3c", "15 deg (review)"), (35, "#cb181d", "35+ deg")],
    )
    write_sld_ramp(
        SLD_DIR / "distance.sld",
        "georag:distance",
        "Euclidean Distance (m)",
        [(0, "#08306b", "0 m"), (100, "#2171b5", "100 m"), (500, "#6baed6", "500 m"), (1500, "#c6dbef", "1500 m"), (4000, "#f7fbff", "4000+ m")],
    )

    # 5. Collect metadata & write validation summary
    summary = {
        "temporal_residual_hybrid": {
            "validation": th_check,
            "rasters": {p.name: raster_meta(p) for p in sorted(th_dir.glob("*.tif"))},
        },
        "boosted_spatial_hybrid": {
            "validation": bs_check,
            "rasters": {p.name: raster_meta(p) for p in sorted(bs_dir.glob("*.tif"))},
        },
        "factor_maps_sample": {
            p.name: raster_meta(p)
            for p in sorted((ROOT / "Factor_Maps").glob("*.tif"))
        },
        "constraints_sample": {
            p.name: raster_meta(p)
            for p in sorted((ROOT / "GeoRAG_Vijayawada" / "gis" / "constraints").glob("*.tif"))
        },
    }
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out = DATA_DIR / "derived_validation.json"
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Prepared layers successfully -> {out}")
    print("temporal_residual_hybrid check:", json.dumps(th_check, indent=2))
    print("boosted_spatial_hybrid check:", json.dumps(bs_check, indent=2))


if __name__ == "__main__":
    main()
