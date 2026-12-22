# GeoRAG-X retrospective temporal hybrid

A stronger spatial benchmark candidate for the requested 91% overall-accuracy target. Stage 1 learns from current-year multiscale spectral features, corresponding pixels across three observation years, 15- and 31-pixel spectral context, elevation, slope, and an estimated baseline population grid. Stage 2 learns a custom spatial residual from spatially out-of-fold Stage 1 scores, probabilities and entropy plus current-year image features. A fixed 0.25 residual strength is applied at inference. Both stages use softened inverse-frequency weights.

There are no class-derived distances, classified maps, raw coordinates, block IDs, road distances or test labels among predictors. The feature construction uses both earlier and later observations and therefore supports retrospective classification of the archived period. Prospective forecasting requires inputs restricted to what was available at prediction time.

The exact year/row/column/reference order is checked against the saved 298,340-pixel benchmark before training. Test blocks are unchanged and were used in earlier experiments. This is a comparative run; estimates of generalization after model selection require a separately locked spatial or external validation set. All maps and changes describe predictions against the project reference label convention, not legal zoning. Neighbour context can share nearby unlabeled imagery across internal cross-fitting folds.

## Reproduce

Install requirements.txt. Use the same aligned Vijayawada index, raw band and label GeoTIFFs, plus the factor map directory with elevation.tif, slope.tif and population_density.tif.

```powershell
$env:OPENBLAS_NUM_THREADS = '4'
$env:OMP_NUM_THREADS = '5'
python train_temporal.py path/to/rasters path/to/Factor_Maps results path/to/previous/held_out_predictions.csv
```

The results include model checkpoints, same-split scores, per-class recall and year-by-year GeoTIFF outputs for both the strengthened first stage and the two-stage hybrid. Use each candidate's own maps together with its scores. The currently distributed portal still uses the previous multiscale hybrid unless rebuilt with these files.

## Observed results

The temporal residual hybrid scored 90.1063% overall accuracy, 88.8831% balanced accuracy, 0.888338 macro-F1, and 0.832478 Kappa. Its temporal first stage reached 90.0607% OA and the previous multiscale hybrid reached 86.9009%. The 91% target was not met. The paired spatial-block interval in results/paired_accuracy_interval.csv compares the two hybrids on the exact same locations. Both candidates' GeoTIFF values were validated against their saved predictions for every held-out sample.
