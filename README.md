# GeoRAG-X — Spatiotemporal Urban Land-Use Intelligence (Vijayawada)

**Project:** GeoRAG-X — Unified Spatiotemporal Geospatial Reasoning Architecture for
Evidence-Grounded and Regulation-Aware Urban Land-Use Intelligence
**Study area:** Vijayawada, Andhra Pradesh, India · Landsat 30 m · 2015 / 2020 / 2025

---

## Live Portal & Project Status

| Module | Directory | Status |
|---|---|---|
| **Web Portal & OGC WMS Service (Member 4)** | `portal/` | **Complete & Live** — FastAPI WMS 1.3.0 / 1.1.1 (31 local layers, 37 catalog entries across 8 groups + verified ISRO Bhuvan / EOX / Terrestris WMS), draggable 2015\|2020\|2025 swipe compare, Transformer/Prithvi/uncertainty/change benchmarks (`portal/benchmarks/`), OSM 2020→2025 deltas, shareable pin URLs, grounded synthesis, citation checker, JSON/print export, 10 SLD styles |
| **Offline Regulatory RAG + Eval** | `GeoRAG_Vijayawada/` & `portal/eval_rag.py` | **Complete** — 20 AP/GoI PDFs (18 indexed, **2,091 chunks**), local ONNX `all-MiniLM-L6-v2` + FAISS + SQLite FTS5 hybrid search (**100% Hit@5, 0.9750 MRR@5** on 20-query benchmark) |
| **GIS Factor Maps & Screening** | `Factor_Maps/`, `GeoRAG_Vijayawada/gis/`, `portal/data/factors/` | **Complete** — 11 aligned 30 m `EPSG:32644` rasters (`1200×1000`, 1,080 km²), historical OSM 2020/2025 road & water distance layers, `vijayawada.gpkg` vectors, 4 binary proxy screening masks |
| **Trained ML Hybrid Track (Track B)** | `results/*.zip`, `GeoRAG_X_Teammate_Handoff/01_Temporal_Hybrid/` | **Complete** — `temporal_residual_hybrid`: **90.11% OA** (298,340 px; **90.24%** on 20k patch-valid subset), 88.88% Bal Acc, 0.8883 Macro F1, 0.8325 Kappa; `boosted_spatial_hybrid`: 86.90% OA + 13-row ablation |
| **Compact Transformers & Prithvi-EO 2.0** | `GeoRAG_X_Teammate_Handoff/02_Transformer_Training/`, `05_Prithvi_Training/` | **Checkpoints & metrics complete** — On identical 20,000 held-out px: Prithvi + Landsat hybrid **88.54%**, MTS compact **84.86%**, DLA-LViT compact **84.85%**, Swin compact **84.75%**, Prithvi frozen 300M head **77.63%** |
| **Transformer Pipeline (Track A full training)** | `src/`, `models/` | **Code complete, NOT trained** — Full-resolution Swin, MTS, DLA-LViT, Prithvi-EO 2.0 (missing raw Landsat stacks & `Training_Samples_Vijayawada_AOI.csv`) |

### Run the Live Web Portal (Windows PowerShell)

```powershell
# 0. Install portal runtime dependencies
pip install -r portal/requirements.txt

# 1. Extract Track B rasters, compute derived change maps & export SLDs (idempotent)
#    (Fresh clones without GeoTIFFs: download the ~4 MB derived raster bundle
#     from a GitHub Release into portal/data/, or run prepare_layers.py after
#     placing results/*.zip + Factor_Maps/ + GeoRAG_Vijayawada/ locally.)
python portal/prepare_layers.py

# 2. Configure optional LLM key in portal/.env (gitignored; copy from portal/.env.example)
#    Supports GEMINI_API_KEY, OPENAI_API_KEY, or OLLAMA_URL; falls back to extractive mode.

# 3. Start WMS + GeoRAG-X Web Portal
uvicorn server:app --app-dir portal --host 127.0.0.1 --port 8000
# Open http://127.0.0.1:8000 (share pins with ?lat=16.5180&lon=80.7283&year=2025)

# 4. Verify portal, WMS, security, Bhuvan proxy & RAG benchmark
python portal/test_portal.py
python portal/eval_rag.py
```

### Critical: 3 Distinct LULC Class-ID Schemas

Do **not** mix palettes, GeoTIFFs, or metrics across these three schemas:

| ID | Track B Hybrid & Handoff (`results/*.zip`, `portal/`, `GeoRAG_X_Teammate_Handoff/`) | Track A Pipeline (`src/georag/config.py`) | Reference Factor/GIS (`Factor_Maps/`, `GeoRAG_Vijayawada/gis/rasters/`) |
|---:|---|---|---|
| `0` | — | Background | — |
| `1` | Built-up (`#d62728`) | Water | Water |
| `2` | Vegetation (`#2ca02c`) | Urban | Trees / Forest |
| `3` | Water (`#1f77b4`) | Soil | Cropland |
| `4` | Open Land (`#bcbd22`) | Vegetation | Built-up |
| `5` | — | — | Grass / Shrub |
| `6` | — | — | Wetland |
| `7` | — | — | Bare Ground |
| `255` | NoData | NoData | NoData |

> **Academic prototype note:** All ML maps are model predictions (not field-verified ground truth), 30 m screening flags are proxy review triggers (not statutory FTL/setback lines), and the regulatory PDF archive is a research prototype (not exhaustive consolidated law). Because `*.tif` and `portal/data/` are gitignored, publish `portal/data/` (~4 MB) as a GitHub Release archive if sharing the repo with evaluators who need live map tiles on a fresh clone.

---

## Track A Details — Advanced Transformer Models for LULC Classification

**Project:** GeoRAG — AI-Powered Geospatial Decision Support System for Sustainable
Land-Use and Urban Planning
**Study area:** Vijayawada, Andhra Pradesh, India · Landsat 30 m · 2015 / 2020 / 2025
**Task:** 4-class land-use / land-cover classification (Water, Urban, Soil, Vegetation)
**Baseline to beat / compare against:** Random Forest and XGBoost (existing results, never overwritten)

---

## Status

| Stage | State |
|---|---|
| Pipeline implementation (all phases) | **Complete** — 15 scripts + shared library |
| Architectures (Swin, MTS, DLA-LViT, Prithvi-EO 2.0) | **Complete** — 3 of 4 smoke-tested |
| End-to-end plumbing validated on synthetic data | **Complete** — all stages exit 0 |
| **Training on the Vijayawada dataset** | **Not done — dataset absent** |
| Real metrics, maps, change statistics | **None — not produced** |

`results/`, `predictions/` and `maps/` are intentionally empty. No accuracy figure,
LULC map or change statistic exists in this repository, and none has been
estimated or filled in. Every number in the artefacts these scripts produce comes
from an actual run.

**Why training has not run:** the five required inputs
(`CORRECTIONS_REQUIRED.md`, `DATASET_BEFORE_AFTER_COMPARISON.csv`,
`FINAL_DATASET_AUDIT.md`, `FINAL_DATASET_STATUS.md`,
`Training_Samples_Vijayawada_AOI.csv`) and the Landsat/NDVI/NDBI/NDWI rasters are
not in the project. `python src/inspect_training_data.py` verifies this and exits
non-zero.

---

## The models

| Model | Temporal input | Channels | Pretrained | Params |
|---|---|---|---|---|
| **Swin Transformer** | 1 frame | 10 | ImageNet (`timm`) | 27.5 M |
| **Multi-Temporal Swin (MTS)** | up to 3 frames | 10 / frame | ImageNet encoder, shared | 37.0 M |
| **DLA-LViT** | 1 frame | 10 | none (from scratch) | 7.6 M |
| **Prithvi-EO 2.0** | up to 3 frames | **exactly 6** (HLS order) | official IBM/NASA | ~300 M |

Parameter counts and latencies above were measured on this machine's CPU.

* **MTS** is a custom architecture — a shared Swin encoder plus a first-order
  temporal-difference branch and a masked temporal Transformer. It is **not** a
  reproduction of any paper.
* **DLA-LViT** is a defined proposal: spatial attention with reduced keys/values
  (level 1) plus squeeze-excitation channel attention (level 2).
* **Prithvi-EO 2.0** uses the official weights via TerraTorch, with the published
  band order and normalisation. Thermal is excluded, never substituted.

All four are **patch-level classification**, not segmentation — the dataset
provides point labels, not dense masks. Full architecture documentation is in
`reports/advanced_model_training_report.md`.

---

## Repository layout

```
models/
  mts/model.py                Multi-Temporal Swin (custom)
  dla_lvit/model.py           Dual-Level Attention Lightweight ViT (proposed)
  swin_transformer/model.py   Swin via timm
  prithvi/model.py            Prithvi-EO 2.0 via TerraTorch
src/
  inspect_training_data.py    PHASE 1 — audit the documents + sample CSV
  prepare_training_data.py    PHASE 2/3 — rasters, grids, alignment, georeferencing
  prepare_image_patches.py    PHASE 4 — patch index, spatial splits, temporal pairing
  train_swin.py               PHASE 5-8 — train + validate
  train_mts.py
  train_dla_lvit.py
  train_prithvi.py
  evaluate_models.py          PHASE 9 — common-protocol metrics
  predict_lulc.py             PHASE 10 — dense LULC maps
  temporal_change_analysis.py PHASE 10 — transition matrices, area tables
  compare_models.py           PHASE 10 — comparison vs RF/XGBoost
  georag/                     shared library (config, geo, data, trainer, metrics, ...)
tests/test_pipeline_e2e.py    synthetic end-to-end harness (self-cleaning)
results/  predictions/  maps/  reports/     generated output (currently empty)
configs/                                     generated run config
requirements.txt
README_TRAINING.md                           step-by-step runbook
```

---

## Quick start

```bash
python -m venv .venv
.venv/Scripts/activate                       # Windows
# source .venv/bin/activate                  # Linux / macOS

pip install --upgrade pip
pip install torch --index-url https://download.pytorch.org/whl/cu121
pip install -r requirements.txt
pip install "terratorch>=1.1"                # only for Prithvi fine-tuning
```

```bash
# 1. audit the dataset documents and the sample CSV
python src/inspect_training_data.py

# 2. verify the rasters, then CONFIRM the manifest it proposes
python src/prepare_training_data.py --autodetect --data-root "path/to/GeoTIFFs"
python src/prepare_training_data.py --manifest results/dataset/raster_manifest.json

# 3. build the patch index + spatial splits
python src/prepare_image_patches.py

# 4. architecture check (no data needed)
python src/train_swin.py --smoke-test

# 5. train
python src/train_swin.py --protocol spatial --anchor-year 2015

# 6. temporal validation (run all three per model)
python src/train_swin.py --protocol temporal --train-years 2015      --test-year 2025
python src/train_swin.py --protocol temporal --train-years 2015 2020 --test-year 2025

# 7. evaluate / map / change / compare
python src/evaluate_models.py --protocol spatial --anchor-year 2015 --split test
python src/predict_lulc.py --models swin_transformer --year 2015 2020 2025
python src/temporal_change_analysis.py --model swin_transformer --years 2015 2020 2025
python src/compare_models.py --baselines results/rf_xgb_baseline.csv --write-report
```

Verify the whole pipeline without any real data:

```bash
python tests/test_pipeline_e2e.py        # ~5 min on CPU, deletes its own output
```

---

## Design decisions worth knowing

* **The CSV is labels and coordinates only.** It has 3 index columns; the model
  needs 10 (7 spectral + 3 index). Patches are cropped from the real rasters.
  Missing bands raise an error — they are never invented or zero-filled.
* **Class IDs are never remapped.** Approved convention: 0 = Background,
  1 = Water, 2 = Urban, 3 = Soil, 4 = Vegetation. Class 0 is excluded from
  supervision by default (`--background` keeps it).
* **Splits are spatial blocks with a buffer.** Patches crossing a block edge are
  dropped, so no training pixel lies inside a test patch window. Splits are
  assigned per location, so a site cannot leak across splits via another year.
* **Cross-year identity is matched in projected metres**, not by `row`/`col`,
  because the 693×669 and 743×743 grids differ.
* **Area maths uses the raster's own projected CRS** (0.0009 km²/pixel at 30 m).
* **Temporal protocols are labelled honestly.** "Train 2015 → test 2020" is a
  genuine future-year transfer test but **not** spatially independent; the runner
  reports how many ground locations the years share.

---

## Scientific caveat

Every metric, map and change figure these scripts produce describes **model
predictions**, not verified ground truth. The class codebook is the project
owner's approved working convention and has not been independently validated, and
source-imagery calibration plus QA/cloud-mask provenance are incomplete per the
dataset audit.

**Do not report land-use-change conclusions until those gaps are closed.**

---

## Documentation

| File | Contents |
|---|---|
| `reports/advanced_model_training_report.md` | Findings, per-model input requirements, full architecture documentation, verification evidence |
| `README_TRAINING.md` | Operational runbook, every command with flags |
| `reports/dataset_preparation_report.md` | Generated by `inspect_training_data.py` (currently: inputs missing) |
