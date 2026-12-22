# GeoRAG-X evidence-driven prototype

Unzip and open index.html in a current browser. Use Show example area or drag an AOI, select a proposed use, and optionally enter a planning question. The local UI and retrieval index work offline. Official citations require internet access.

## Implemented abstract components

- Landsat-derived NDVI, NDBI and NDWI for 2015, 2020 and 2025, and corresponding boosted-spatial-hybrid LULC maps. The AOI computes class shares over valid pixels. Built-up gains and losses use common valid 2015 and 2025 pixels.
- Terrain, road distance, water distance, and surrounding development intensity. The latter is the predicted built-up share among valid pixels in an eight-pixel ring. Water distances use a 2015 map and roads a 2026 snapshot. Neither represents a certified boundary or road access entitlement.
- Eight curated, source-linked regulatory passage summaries. The offline BM25 index ranks passages using proposed use, selected AOI evidence and optional text. A deterministic generator composes the resulting cited review. It uses no external LLM and does not infer a confirmed zoning designation.
- An uncertainty indicator from agreement of the boosted spatial hybrid and the independent-architecture neural hybrid trained on the same benchmark. Agreement is not a calibrated probability. Availability and coverage are reported explicitly.

## Evaluation included

- The Member 2 boosted spatial hybrid scored 86.90% overall and 87.48% balanced accuracy against project labels on the reused spatial benchmark.
- change_evaluation.json reports paired-date built-up transition performance on common georeferenced held-out pixels. Macro-F1 was 0.579, 0.553, and 0.562 for 2015–2020, 2020–2025, and 2015–2025 respectively. These are project-reference results.
- retrieval_evaluation.json reports Recall@4 on seven developer-authored fixtures. This checks retrieval function on curated cases. These fixtures were not an independent expert-judged set.
- uncertainty_evaluation.json reports measured reference accuracy when the two classifiers agree or disagree. The site displays agreement as a proxy and does not certify a parcel-level prediction.
- Node portal checks exercised map selection and coverage, year/layer switching, a planning query and cited output. Independent applicability, citation correctness, and field-based change validation remain pending.

## Input needed for confirmed parcel-specific applicability

Use a georeferenced, officially notified zoning and jurisdiction layer with adoption/effective dates, relevant certified parcel and waterbody boundaries, and a reviewed official document corpus with amendments. The APCRDA index links a proposed map. That listing does not verify an adopted zone for a selected plot. This version marks the legal applicability status unresolved and returns evidence-linked review items.

## Rebuild the raster payload

Install numpy and rasterio, then run:

```powershell
python build_data.py path/to/boosted_spatial_hybrid path/to/Factor_Maps path/to/indices path/to/neural_hybrid_results data.js
```

All yearly prediction and index rasters must share their original reference grid. The portable package needs no API key.
