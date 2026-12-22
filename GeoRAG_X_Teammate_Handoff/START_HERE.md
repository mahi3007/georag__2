# GeoRAG-X teammate handoff

Unzip this package once. Open the folder for your task.

| Folder | What to open |
| --- | --- |
| 01_Temporal_Hybrid | README.md and results/comparison.csv for the final Member 2 model. Use results/temporal_residual_hybrid/ for the three annual GeoTIFFs and change tables. |
| 02_Transformer_Training | comparison.csv and README.md. The results/, swin/, and mts/ folders contain tested checkpoints, predictions and per-class metrics for DLA-LViT, Swin and MTS. |
| 03_Member2_Ablations | README.md and results/multiscale_ablation.csv for the multiscale experiments and ablation study. |
| 04_Portal_Demo | **Legacy static demo** (displays older 86.90% map). For the latest 90.11% `temporal_residual_hybrid` portal, run `portal/` at the repo root (`uvicorn server:app --app-dir portal`). |

## Match scores to files

- The temporal residual hybrid reached 90.11% overall accuracy on 298,340 held-out pixels. Its GeoTIFFs use 1 = Built-up, 2 = Vegetation, 3 = Water, 4 = Open Land, 255 = NoData.
- On the identical 20,000-pixel patch-valid subset, the temporal hybrid reached 90.24%, DLA-LViT 84.85%, Swin 84.75%, and MTS 84.86%. The three transformer checkpoints use compact CPU configurations. Prithvi results are included in 05_Prithvi_Training.
- **Legacy note:** `04_Portal_Demo/` displays the earlier 86.90% multiscale boosted spatial hybrid. The live FastAPI portal in `../../portal/` already integrates the latest 90.11% `temporal_residual_hybrid` maps plus `Transformer_Comparison.csv`, `uncertainty_evaluation.json`, and `change_evaluation.json` (mirrored in `../../portal/benchmarks/`).
- The ablation CSV applies to the multiscale models in 03_Member2_Ablations.
- Rerunning training needs the original aligned Landsat, index, label, and factor rasters. The trained checkpoints, model outputs, and demo are included here. The raw rasters are distributed separately.
- Portal regulatory results are preliminary. Official parcel zoning and independent regulatory validation remain pending.

Repository mirror (active portal & benchmarks): https://github.com/mahi3007/georag__2
Upstream teammate results: https://github.com/Sathvikagutti/georag__2/tree/main/results


## Prithvi and final comparison

Open 05_Prithvi_Training for the trained head, classifier weights and predictions. The Prithvi + Landsat hybrid achieved 88.54% overall accuracy, 86.60% balanced accuracy and 0.8692 macro-F1. See Transformer_Comparison.csv for results on the same 20,000 held-out pixels. The official Prithvi backbone stays frozen and is obtained separately through TerraTorch. The existing Temporal Hybrid scored 90.24% on this subset.
