"""Fresh spatial LULC experiment on aligned Vijayawada rasters."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import rasterio.transform
import xgboost as xgb
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform
from scipy.ndimage import convolve, uniform_filter
from scipy.special import softmax
from sklearn.metrics import balanced_accuracy_score, cohen_kappa_score, confusion_matrix, f1_score
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler
from sklearn.utils.class_weight import compute_sample_weight
from custom_models import ContextRoutedResidualClassifier, SpectralGatedClassifier, train

YEARS = (2015, 2020, 2025)
NAMES = ["Built-up", "Vegetation", "Water", "Open Land"]
NODATA = 255


def patch_features(spectra, bands, valid):
    """Create mask-aware spectral and reflectance statistics at three scales."""
    center = np.concatenate((spectra, bands), axis=-1)
    summaries = []
    for size in (3, 7, 15):
        support = uniform_filter(valid.astype(np.float32), size=size, mode="constant")
        for band in center.transpose(2, 0, 1):
            value = np.where(valid, band, 0)
            first = uniform_filter(value, size=size, mode="constant")
            second = uniform_filter(value * value, size=size, mode="constant")
            mu = np.divide(first, support, out=np.zeros_like(first), where=support > 1e-6)
            square = np.divide(second, support, out=np.zeros_like(second), where=support > 1e-6)
            summaries.extend((mu, np.sqrt(np.maximum(square - mu * mu, 0))))
    features = np.concatenate((center, np.stack(summaries, axis=-1)), axis=-1)
    features[~valid] = np.nan
    return features


def read_grids(root):
    grids, labels, context = [], [], []
    profile = None
    kernel = np.ones((3, 3), dtype=np.float32)
    kernel[1, 1] = 0
    for year in YEARS:
        with rasterio.open(root / f"Vijayawada_Indices_{year}.tif") as source:
            if source.descriptions != ("NDVI", "NDBI", "NDWI"):
                raise ValueError(f"Unexpected index band descriptions for {year}: {source.descriptions}")
            if profile is None:
                profile = source.profile
            assert_profile = profile
            if (source.crs, source.transform, source.shape) != (
                assert_profile["crs"], assert_profile["transform"], (assert_profile["height"], assert_profile["width"])
            ):
                raise ValueError(f"Grid mismatch in indices raster for {year}")
            spectra = source.read(masked=True).astype(np.float32).filled(np.nan).transpose(1, 2, 0)
        valid = np.isfinite(spectra).all(axis=2) & (np.abs(spectra) <= 1.00001).all(axis=2)
        with rasterio.open(root / f"Vijayawada_Landsat_{year}.tif") as optical:
            if (optical.crs, optical.transform, optical.shape) != (
                assert_profile["crs"], assert_profile["transform"], valid.shape
            ):
                raise ValueError(f"Grid mismatch in Landsat raster for {year}")
            opt_desc = tuple((value or "").lower() for value in (optical.descriptions or ())[:6])
            if opt_desc != ("blue", "green", "red", "nir", "swir1", "swir2"):
                raise ValueError(f"Unexpected Landsat band descriptions for {year}: {optical.descriptions}")
            bands = optical.read([1, 2, 3, 4, 5, 6], masked=True).astype(np.float32).filled(np.nan)
            bands = bands.transpose(1, 2, 0)
        valid &= np.isfinite(bands).all(axis=-1)
        spectra[~valid] = np.nan
        with rasterio.open(root / f"Vijayawada_LandUse_Labels_{year}.tif") as source:
            src_label = source.read(1)
            if source.nodata is not None:
                src_label = np.where(src_label == source.nodata, 0, src_label)
            label = np.zeros(valid.shape, np.uint8)
            reproject(
                src_label.astype(np.uint8),
                label,
                src_transform=source.transform,
                src_crs=source.crs,
                src_nodata=0,
                dst_transform=assert_profile["transform"],
                dst_crs=assert_profile["crs"],
                dst_nodata=0,
                resampling=Resampling.nearest,
            )
        count = convolve(valid.astype(np.float32), kernel, mode="constant")
        contrast = []
        for band in spectra.transpose(2, 0, 1):
            total = convolve(np.where(valid, band, 0), kernel, mode="constant")
            mean = np.divide(total, count, out=band.copy(), where=count > 0)
            contrast.append(mean - band)
        grids.append(patch_features(spectra, bands, valid))
        labels.append(label)
        context.append(np.stack(contrast, axis=-1))
    if profile is None:
        raise RuntimeError("No input rasters were loaded")
    return np.stack(grids), np.stack(labels), np.stack(context), profile


def scores(truth, prediction):
    return [np.mean(truth == prediction), balanced_accuracy_score(truth, prediction),
            f1_score(truth, prediction, average="macro", zero_division=0), cohen_kappa_score(truth, prediction)]


def fit_stage_one(x, y, fit, targets):
    scale = StandardScaler().fit(x[fit])
    model = SpectralGatedClassifier(48)
    params = train(model, scale.transform(x[fit]), y[fit], compute_sample_weight("balanced", y[fit]), epochs=24)
    out = [model.forward(scale.transform(t).astype(np.float32), params)[0] for t in targets]
    return out, scale, params


def nodes(x, context, logits):
    probs = softmax(logits, axis=1)
    entropy = -(probs * np.log(np.clip(probs, 1e-12, 1))).sum(axis=1)
    return np.column_stack((x, logits, probs, context, entropy))


def write_map(path, image, profile):
    profile = dict(profile, driver="GTiff", count=1, dtype="uint8", nodata=NODATA, compress="deflate")
    with rasterio.open(path, "w", **profile) as output:
        output.write(image, 1)
        output.update_tags(class_1=NAMES[0], class_2=NAMES[1], class_3=NAMES[2], class_4=NAMES[3])


def changes(images, profile, output):
    west, south, east, north = rasterio.transform.array_bounds(profile["height"], profile["width"], profile["transform"])
    target, width, height = calculate_default_transform(profile["crs"], "EPSG:32644", profile["width"],
                                                        profile["height"], west, south, east, north, resolution=30)
    common = np.all(images != NODATA, axis=0)
    aligned = []
    for image in images:
        grid = np.full((height, width), NODATA, dtype=np.uint8)
        reproject(np.where(common, image, NODATA).astype(np.uint8), grid, src_transform=profile["transform"],
                  src_crs=profile["crs"], src_nodata=NODATA, dst_transform=target, dst_crs="EPSG:32644",
                  dst_nodata=NODATA, resampling=Resampling.nearest)
        aligned.append(grid)
    valid = np.all(np.stack(aligned) != NODATA, axis=0)
    summary, transitions = [], []
    for year, image in zip(YEARS, aligned):
        for code in range(1, 5):
            count = int(np.count_nonzero(image[valid] == code))
            summary.append((year, code, NAMES[code - 1], count, count * .0009))
    for i, j in ((0, 1), (1, 2), (0, 2)):
        before, after = aligned[i][valid], aligned[j][valid]
        for a in range(1, 5):
            for b in range(1, 5):
                count = int(np.count_nonzero((before == a) & (after == b)))
                transitions.append((YEARS[i], YEARS[j], a, b, a * 10 + b, count, count * .0009))
    pd.DataFrame(summary, columns=["year", "class_id", "class_name", "pixels", "area_km2"]).to_csv(
        output / "urban_growth_summary.csv", index=False)
    pd.DataFrame(transitions, columns=["from_year", "to_year", "from_class", "to_class", "transition", "pixels",
                                       "area_km2"]).to_csv(output / "transition_areas.csv", index=False)


def main():
    args = argparse.ArgumentParser()
    args.add_argument("rasters", type=Path)
    args.add_argument("output", type=Path)
    args.add_argument("--reference", type=Path)
    cfg = args.parse_args()
    cfg.output.mkdir(parents=True, exist_ok=True)
    grids, label, contrasts, profile = read_grids(cfg.rasters)
    valid = np.isfinite(grids).all(axis=-1)
    labeled = valid & np.isin(label, [1, 2, 3, 4])
    year, row, col = np.where(labeled)
    x, c, y = grids[labeled], contrasts[labeled], label[labeled].astype(int) - 1
    rr, cc = np.indices(label.shape[1:])
    lon, lat = rasterio.transform.xy(profile["transform"], rr.ravel(), cc.ravel())
    e, n = transform(profile["crs"], "EPSG:32644", lon, lat)
    east = np.floor(np.asarray(e) / 1000).astype(np.int64)
    north = np.floor(np.asarray(n) / 1000).astype(np.int64)
    block = (east * 100_000 + north).reshape(rr.shape)[row, col]
    # Deterministic contiguous strips with 1 km guard blocks between roles.
    strip = east.reshape(rr.shape)[row, col] % 12
    train_rows = np.flatnonzero(np.isin(strip, [0, 1, 2, 3, 4, 5]))
    test_rows = np.flatnonzero(np.isin(strip, [7, 8, 9, 10]))
    if len(train_rows) == 0 or len(test_rows) == 0:
        raise ValueError(f"Empty spatial split: train={len(train_rows)}, test={len(test_rows)}")
    if set(block[train_rows]) & set(block[test_rows]):
        raise ValueError("Spatial leakage detected: train and test blocks overlap")
    rng = np.random.default_rng(42)
    cap = min(150000, len(train_rows))
    fit = np.sort(rng.choice(train_rows, size=cap, replace=False))
    print(f"Training sample {len(fit)}; held-out pixels {len(test_rows)}", flush=True)
    if len(np.unique(block[fit])) < 3:
        raise ValueError("At least 3 unique spatial blocks are required for 3-fold GroupKFold")
    oof = np.empty((len(fit), 4), np.float32)
    for a, b in GroupKFold(3).split(x[fit], y[fit], block[fit]):
        output, _, _ = fit_stage_one(x, y, fit[a], [x[fit[b]]])
        oof[b] = output[0]
    (held,), scaler, first = fit_stage_one(x, y, fit, [x[test_rows]])
    stage_model = SpectralGatedClassifier(48)
    print("Stage one and cross-fitting done", flush=True)
    train_nodes = nodes(x[fit], c[fit], oof)
    second_scale = StandardScaler().fit(train_nodes)
    second_model = ContextRoutedResidualClassifier(48)
    second = train(second_model, second_scale.transform(train_nodes), y[fit],
                   compute_sample_weight("balanced", y[fit]), offset=oof, epochs=24)

    def predict(features, context, stage):
        data = second_scale.transform(nodes(features, context, stage)).astype(np.float32)
        return (stage + second_model.forward(data, second)[0]).argmax(1)

    hybrid = predict(x[test_rows], c[test_rows], held)
    maps = np.full(label.shape, NODATA, dtype=np.uint8)
    dense_features, dense_context = grids[valid], contrasts[valid]
    dense_output = []
    for start in range(0, len(dense_features), 32768):
        s = slice(start, start + 32768)
        dense_logits = stage_model.forward(scaler.transform(dense_features[s]).astype(np.float32), first)[0]
        dense_output.append(predict(dense_features[s], dense_context[s], dense_logits))
    if dense_output:
        maps[valid] = np.concatenate(dense_output) + 1
    print("Custom hybrid fitted and dense inference finished", flush=True)
    baseline = xgb.XGBClassifier(n_estimators=170, max_depth=5, n_jobs=4, random_state=42)
    baseline.fit(x[fit], y[fit], sample_weight=compute_sample_weight("balanced", y[fit]))
    pred = {"same_feature_xgboost": baseline.predict(x[test_rows]), "custom_stage_one": held.argmax(1),
            "custom_hybrid": hybrid}
    test_y = y[test_rows]
    ref_path = cfg.reference if cfg.reference else Path("outputs/fresh_member2/results/held_out_predictions.csv")
    if not ref_path.exists():
        raise FileNotFoundError(f"Reference predictions CSV not found: {ref_path}. Pass --reference explicitly.")
    old = pd.read_csv(ref_path)
    if not np.array_equal(
        old[["year", "row", "col", "reference"]].to_numpy(),
        np.column_stack((np.asarray(YEARS)[year[test_rows]], row[test_rows], col[test_rows], test_y + 1)),
    ):
        raise ValueError("Held-out prediction coordinates or labels do not match reference CSV")
    if "custom_hybrid" not in old.columns:
        raise ValueError(f"Reference CSV is missing 'custom_hybrid' column: {ref_path}")
    pred["previous_three_index_hybrid"] = np.asarray(old["custom_hybrid"], dtype=np.int64) - 1
    metrics = {name: scores(test_y, values) for name, values in pred.items()}
    table = pd.DataFrame(metrics, index=["OA", "Balanced accuracy", "Macro F1", "Kappa"]).T
    table.to_csv(cfg.output / "final_model_results.csv", index_label="model")
    cm = confusion_matrix(test_y, hybrid, labels=np.arange(4))
    pd.DataFrame(cm, index=NAMES, columns=NAMES).to_csv(cfg.output / "hybrid_confusion.csv")
    pd.DataFrame({"year": np.asarray(YEARS)[year[test_rows]], "row": row[test_rows], "col": col[test_rows],
                  "block": block[test_rows], "reference": test_y + 1,
                  **{name: values + 1 for name, values in pred.items()}}).to_csv(
        cfg.output / "held_out_predictions.csv", index=False)
    for year_value, image in zip(YEARS, maps):
        write_map(cfg.output / f"hybrid_lulc_{year_value}.tif", image, profile)
    changes(maps, profile, cfg.output)
    np.savez(cfg.output / "stage_one.npz", *first, mean=scaler.mean_, scale=scaler.scale_)
    np.savez(cfg.output / "stage_two.npz", *second, mean=second_scale.mean_, scale=second_scale.scale_)
    summary = dict(train_rows=len(fit), test_rows=len(test_rows), training_blocks=len(np.unique(block[fit])),
                   test_blocks=len(np.unique(block[test_rows])), map_valid_pixels=dict(zip(YEARS, valid.sum(axis=(1,2)).tolist())))
    (cfg.output / "run_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(table.to_string(), flush=True)


if __name__ == "__main__":
    main()
