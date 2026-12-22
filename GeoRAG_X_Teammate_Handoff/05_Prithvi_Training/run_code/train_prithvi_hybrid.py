# GeoRAG-X: Prithvi embeddings + multiscale temporal classifier
from pathlib import Path
import sys, json, shutil
import numpy as np
import pandas as pd
import torch
import rasterio
from rasterio.warp import transform
from scipy.ndimage import uniform_filter
from xgboost import XGBClassifier
from sklearn.utils.class_weight import compute_sample_weight

root = Path('/content/prithvi_run')
sys.path.insert(0, str(root))
from train_prithvi import load_rasters, encode, measure, YEARS
from prithvi_model import PrithviLULC
assert torch.cuda.is_available()
images, labels, good, profile = load_rasters(root / 'rasters')
rr, cc = np.indices(labels.shape[1:])
lon, lat = rasterio.transform.xy(profile['transform'], rr.ravel(), cc.ravel())
east, _ = transform(profile['crs'], 'EPSG:32644', lon, lat)
strip = (np.floor(np.asarray(east) / 1000).astype(int) % 12).reshape(rr.shape)
rng = np.random.default_rng(42)
train = np.argwhere(good & np.isin(labels, [1, 2, 3, 4]) & np.isin(strip, [0, 1, 2, 3, 4, 5]))
train = train[np.sort(rng.choice(len(train), 52000, replace=False))]
benchmark = pd.read_csv(root / 'benchmark.csv')
test = np.column_stack((benchmark.year.map(dict(zip(YEARS, range(3)))), benchmark.row, benchmark.col)).astype(int)
assert np.array_equal(labels[tuple(test.T)], benchmark.reference.to_numpy())
assert good[tuple(test.T)].all() and np.isin(strip[test[:,1], test[:,2]], [7, 8, 9, 10]).all()

def normalized(a, b):
    return np.divide(a-b, a+b, out=np.full_like(a, np.nan), where=np.abs(a+b)>1e-6)

bands = images.transpose(0, 2, 3, 1)
_, green, red, nir, swir1, _ = np.moveaxis(bands, -1, 0)
indices = np.stack((normalized(nir, red), normalized(swir1, nir), normalized(green, nir)), axis=-1)
centers = np.concatenate((bands, indices), axis=-1)

def spectral_features(rows):
    year, row, col = rows.T
    output = [centers[year, row, col]]
    for i in range(len(YEARS)):
        output.append(centers[i, row, col])
    for size in (3, 7, 15, 31):
        summary = np.empty((len(rows), 18), dtype=np.float32)
        for i in range(len(YEARS)):
            selection = year == i
            sampled = (row[selection], col[selection])
            for j in range(9):
                band = centers[i, :, :, j]
                valid = np.isfinite(band)
                v = np.where(valid, band, 0)
                support = uniform_filter(valid.astype(np.float32), size=size, mode='constant')
                mean = np.divide(uniform_filter(v, size=size, mode='constant'), support, out=np.full_like(v, np.nan), where=support>1e-6)
                square = np.divide(uniform_filter(v*v, size=size, mode='constant'), support, out=np.full_like(v, np.nan), where=support>1e-6)
                summary[selection, 2*j] = mean[sampled]
                summary[selection, 2*j+1] = np.sqrt(np.maximum(square-mean*mean, 0))[sampled]
        output.append(summary)
    return np.column_stack(output)

print('Generating official Prithvi embeddings for 52,000 training and 20,000 test patches', flush=True)
model = PrithviLULC(num_frames=1, variant='300', pretrained=True, patch_size=32, frozen_backbone=True).cuda().eval()
train_embed = encode(model, images, train).numpy()
test_embed = encode(model, images, test).numpy()
print('Embeddings ready; fitting classification models', flush=True)
train_spectral, test_spectral = spectral_features(train), spectral_features(test)
y = labels[tuple(train.T)].astype(int) - 1
truth = benchmark.reference.to_numpy()
weights = np.sqrt(compute_sample_weight('balanced', y))
out = Path('/content/prithvi_improved_results'); out.mkdir(exist_ok=True)
metrics = {}
for name, a, b in [('prithvi_embeddings_only', train_embed, test_embed), ('spectral_temporal_only', train_spectral, test_spectral), ('prithvi_spectral_temporal_hybrid', np.column_stack((train_embed, train_spectral)), np.column_stack((test_embed, test_spectral)))]:
    clf = XGBClassifier(n_estimators=260, max_depth=6, learning_rate=.08, subsample=.9, colsample_bytree=.8, tree_method='hist', device='cuda', random_state=42)
    clf.fit(a, y, sample_weight=weights)
    predicted = clf.predict(b) + 1
    benchmark[name] = predicted
    metrics[name] = measure(truth, predicted)
    clf.save_model(out / (name + '.json'))
    print(name, metrics[name], flush=True)
metrics['previous_frozen_prithvi_head'] = json.loads((root / 'results/metrics.json').read_text())['prithvi_300m_frozen_backbone']
metrics['temporal_hybrid_same_pixels'] = measure(truth, benchmark.temporal_residual_hybrid)
benchmark.to_csv(out / 'predictions.csv', index=False)
(out / 'metrics.json').write_text(json.dumps(metrics, indent=2))
shutil.make_archive('/content/GeoRAG_X_Prithvi_Improved_Results', 'zip', out)
print('Improved Prithvi benchmark completed', json.dumps(metrics, indent=2))