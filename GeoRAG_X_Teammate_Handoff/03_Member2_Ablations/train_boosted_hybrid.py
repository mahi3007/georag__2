"""Evaluate a boosted spectral model with a custom spatial residual stage."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import transform
from sklearn.metrics import confusion_matrix
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler
from sklearn.utils.class_weight import compute_sample_weight
from xgboost import XGBClassifier

from custom_models import ContextRoutedResidualClassifier, train
from train_map import YEARS, NAMES, NODATA, changes, nodes, read_grids, scores, write_map

CORRECTION_STRENGTH = .25


def boosted(x, y, rows):
    model = XGBClassifier(n_estimators=170, max_depth=5, n_jobs=4, random_state=42)
    model.fit(x[rows], y[rows], sample_weight=compute_sample_weight("balanced", y[rows]))
    return model


def run(root, output):
    grids, label, context, profile = read_grids(root)
    valid = np.isfinite(grids).all(axis=-1)
    labeled = valid & np.isin(label, [1, 2, 3, 4])
    year, row, col = np.where(labeled)
    x, c, y = grids[labeled], context[labeled], label[labeled].astype(int) - 1
    rr, cc = np.indices(label.shape[1:])
    lon, lat = rasterio.transform.xy(profile["transform"], rr.ravel(), cc.ravel())
    e, n = transform(profile["crs"], "EPSG:32644", lon, lat)
    east = np.floor(np.asarray(e).reshape(rr.shape)[row, col] / 1000).astype(int)
    north = np.floor(np.asarray(n).reshape(rr.shape)[row, col] / 1000).astype(int)
    block = east * 10000 + north
    fit_pool = np.flatnonzero(np.isin(east % 12, [0, 1, 2, 3, 4, 5]))
    held = np.flatnonzero(np.isin(east % 12, [7, 8, 9, 10]))
    fit = np.sort(np.random.default_rng(42).choice(fit_pool, min(150000, len(fit_pool)), replace=False))
    assert not set(block[fit]) & set(block[held])
    old = pd.read_csv(output / "held_out_predictions.csv")
    assert np.array_equal(old[["year", "row", "col", "reference"]].to_numpy(),
                          np.column_stack((np.asarray(YEARS)[year[held]], row[held], col[held], y[held] + 1)))

    oof = np.empty((len(fit), 4), np.float32)
    for index, (a, b) in enumerate(GroupKFold(3).split(x[fit], y[fit], block[fit]), 1):
        oof[b] = boosted(x, y, fit[a]).predict(x[fit[b]], output_margin=True)
        print(f"Boosted cross-fitting fold {index}/3", flush=True)
    first = boosted(x, y, fit)
    first.save_model(output / "boosted_stage_one.json")
    samples = nodes(x[fit], c[fit], oof)
    scale = StandardScaler().fit(samples)
    correction = ContextRoutedResidualClassifier(48)
    weights = compute_sample_weight("balanced", y[fit])
    params = train(correction, scale.transform(samples), y[fit], weights, offset=oof, epochs=24)
    np.savez(output / "boosted_stage_two.npz", *params, mean=scale.mean_, scale=scale.scale_)

    def predict(features, local):
        base = first.predict(features, output_margin=True)
        inputs = scale.transform(nodes(features, local, base)).astype(np.float32)
        delta = correction.forward(inputs, params)[0]
        return base.argmax(1), (base + CORRECTION_STRENGTH * delta).argmax(1)

    base, hybrid = predict(x[held], c[held])
    assert np.array_equal(base + 1, old.same_feature_xgboost.to_numpy())
    old["boosted_spatial_hybrid"] = hybrid + 1
    old.to_csv(output / "held_out_predictions.csv", index=False)
    table = pd.read_csv(output / "final_model_results.csv", index_col=0)
    table.loc["boosted_spatial_hybrid"] = scores(y[held], hybrid)
    table.to_csv(output / "final_model_results.csv")

    for name, model_index in (("boosted_base", 0), ("boosted_spatial_hybrid", 1)):
        folder = output / name
        folder.mkdir(exist_ok=True)
        model_maps = np.full(label.shape, NODATA, np.uint8)
        for i, year_value in enumerate(YEARS):
            features, local = grids[i][valid[i]], context[i][valid[i]]
            chunks = []
            for start in range(0, len(features), 32768):
                sl = slice(start, start + 32768)
                chunks.append(predict(features[sl], local[sl])[model_index])
            model_maps[i][valid[i]] = np.concatenate(chunks) + 1
            write_map(folder / f"lulc_{year_value}.tif", model_maps[i], profile)
            select = year[held] == i
            expected = (base if model_index == 0 else hybrid)[select] + 1
            assert np.array_equal(model_maps[i, row[held][select], col[held][select]], expected)
        changes(model_maps, profile, folder)
        cm = confusion_matrix(y[held], base if model_index == 0 else hybrid, labels=np.arange(4))
        pd.DataFrame(cm, index=NAMES, columns=NAMES).to_csv(folder / "confusion.csv")
        pd.DataFrame({"class_name": NAMES, "support": cm.sum(1), "recall": np.diag(cm) / cm.sum(1)}).to_csv(
            folder / "per_class.csv", index=False)
    (output / "boosted_config.json").write_text(json.dumps({"correction_strength": CORRECTION_STRENGTH}, indent=2))
    print(table.to_string(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("rasters", type=Path)
    parser.add_argument("output", type=Path)
    cfg = parser.parse_args()
    run(cfg.rasters, cfg.output)
