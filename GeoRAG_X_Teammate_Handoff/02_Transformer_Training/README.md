# GeoRAG-X compact transformer benchmark

This experiment trains compact CPU versions of the repository's models on 32×32 real Landsat patches. The DLA-LViT uses the repository's spatial-reduction and channel-attention blocks. Swin and MTS use compact Swin backbones trained from scratch. MTS receives the anchor year and available earlier observations in chronological order. Its anchor is in the last slot.

The nine channels are NDVI, NDBI, NDWI, Blue, Green, Red, NIR, SWIR1 and SWIR2. Project-reference labels are 1 Built-up, 2 Vegetation, 3 Water, and 4 Open Land. Weights balance classes using the square root of inverse frequency. Normalization uses the training sample. Validation selects the epoch by macro-F1. Train, validation and test strips are spatially disjoint and separated by guard strips. The same 20,000 patch-valid held-out pixels are used for transformer comparisons and for rescoring the existing temporal hybrid. These are subset results on a reused benchmark against the project labels. The temporal hybrid uses future-year images for historical classification.

## Run

Use Python with torch, torchvision, timm, numpy, pandas, scipy, scikit-learn and rasterio installed. Supply the original aligned index, band and label rasters, plus the temporal hybrid's held-out predictions.

```powershell
python train_transformers.py path/to/rasters path/to/held_out_predictions.csv results --model dla_lvit
python train_transformers.py path/to/rasters path/to/held_out_predictions.csv swin --model swin
python train_transformers.py path/to/rasters path/to/held_out_predictions.csv mts --model mts
```

The output checkpoint contains model configuration, weights, feature scaling, and class names. The respective metrics.json files include sample counts, per-epoch validation metrics and the same-pixel test comparison. Prithvi fine-tuning requires TerraTorch and the official pretrained checkpoint and is outside this CPU run.

The experiment uses the locally available georag__2 source snapshot. The exact latest teammate fork revision was unavailable to Git in this environment. The 90.11% temporal hybrid result reported elsewhere uses a larger test set of 298,340 pixels. The comparison here uses only the identical 20,000 patch-valid test pixels.

Open comparison.csv for the model ranking and the three run folders for the individual checkpoints and per-class results. To confirm the packaged evaluation and reload the checkpoints, run python verify_benchmark.py.
