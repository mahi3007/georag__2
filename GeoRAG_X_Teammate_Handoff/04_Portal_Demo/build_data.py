"""Build an offline portal payload on the trained model's geographic grid."""
import argparse
import base64
import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import reproject, Resampling

YEARS = (2015, 2020, 2025)


def encode(values):
    return base64.b64encode(np.ascontiguousarray(values)).decode("ascii")


def build(maps, factors, indices, alternate):
    layers, ndvi, ndbi, ndwi, alternative, grids = {}, {}, {}, {}, {}, {}
    for year in YEARS:
        with rasterio.open(maps / f"lulc_{year}.tif") as ds:
            signature = (ds.shape, ds.crs, ds.transform)
            if year == YEARS[0]:
                reference, extent = signature, list(ds.bounds)
            assert reference == signature and ds.nodata == 255
            pixels = ds.read(1)
            assert np.isin(pixels, [1, 2, 3, 4, 255]).all()
            layers[year] = encode(pixels)
        with rasterio.open(alternate / f"hybrid_lulc_{year}.tif") as ds:
            assert reference == (ds.shape, ds.crs, ds.transform) and ds.nodata == 255
            alternative[year] = encode(ds.read(1))
        with rasterio.open(indices / f"Vijayawada_Indices_{year}.tif") as ds:
            assert reference == (ds.shape, ds.crs, ds.transform)
            assert ds.descriptions == ("NDVI", "NDBI", "NDWI")
            for number, target in enumerate((ndvi, ndbi, ndwi), 1):
                band = ds.read(number, masked=True).filled(np.nan)
                valid = np.isfinite(band) & (pixels != 255)
                values = np.full(ds.shape, 65535, dtype="<u2")
                values[valid] = np.round((np.clip(band[valid], -1, 1) + 1) * 1000).astype(np.uint16)
                target[year] = encode(values)
    shape, crs, transform = reference
    for name, scale in (("slope", 10), ("distance_water", 1), ("distance_roads", 1)):
        projected = np.full(shape, np.nan, dtype=np.float32)
        with rasterio.open(factors / f"{name}.tif") as ds:
            reproject(rasterio.band(ds, 1), projected, src_nodata=ds.nodata, dst_crs=crs,
                      dst_transform=transform, dst_nodata=np.nan, resampling=Resampling.nearest)
        valid = np.isfinite(projected) & (projected >= 0) & (projected * scale < 65534)
        values = np.full(shape, 65535, dtype="<u2")
        values[valid] = np.round(projected[valid] * scale).astype(np.uint16)
        grids[name] = encode(values)
    return dict(width=shape[1], height=shape[0], extent=extent, layers=layers, ndvi=ndvi, ndbi=ndbi, ndwi=ndwi,
                alternative=alternative, factors=grids)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ["maps", "factors", "indices", "alternate", "output"]:
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    args.output.write_text("window.GEORAG_DATA = " + json.dumps(
        build(args.maps, args.factors, args.indices, args.alternate), separators=(",", ":")) + ";", encoding="utf-8")
