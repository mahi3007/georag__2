# Vijayawada multiscale spectral and spatial hybrid

This run extends the fresh Member 2 experiment with six Landsat bands and local mean and standard-deviation features at 3, 7 and 15 pixels. Three indices and six bands supply nine central values and 54 mask-aware neighbourhood summaries. The two custom networks use spectral gating and class-specific residual routing. Neighbouring raw image values provide context without using neighbouring class labels. The 15-pixel window extends at most seven pixels in each direction, within the outer training/test guard separation.

Place the six original index/label GeoTIFFs and three aligned Vijayawada_Landsat_YYYY.tif GeoTIFFs in one data folder. The spectral stack and index raster grid were checked for each year. NDVI recomputed from the source Red and NIR bands agreed within 3e-8 on their shared finite masks. Use the original fresh-run held-out_predictions.csv to confirm exact hold-out identity.

```powershell
python -m pip install -r requirements.txt
$env:OPENBLAS_NUM_THREADS = '4'
$env:OMP_NUM_THREADS = '4'
python train_map.py path/to/rasters results --reference path/to/previous/held_out_predictions.csv
```

The fixed training sample, held-out spatial strips, class encoding and three spatial cross-fitting folds follow the previous run. Balanced sample weights, label smoothing, train-fitted scaling, Adam and L2 regularization are used. Same-feature XGBoost and Stage 1 are included as controls. The comparison isolates Stage 2 on the new features. Changes against the earlier three-index run include both the richer inputs and wider networks, so those gains should be attributed to the combined revision.

Class IDs are 1 Built-up, 2 Vegetation, 3 Water, 4 Open Land and 255 NoData. GeoTIFFs contain model estimates for valid Landsat-index coverage, not verified zoning. The change tables use shared valid coverage and 30 m UTM pixel areas. The hold-out has been used in more than one experiment. Treat the comparison as a same-split benchmark and use independent labelled areas or a separately locked spatial holdout before making a final selected-model generalization claim. The training experiment does not validate changes independently.

## Boosted custom spatial variant

After the neural comparison, a second hybrid candidate was defined using XGBoost for the spectral/texture classifier and the custom context-routed network for the logit correction. The learned correction enters at a fixed strength of 0.25. Three spatial folds are used to create out-of-fold first-stage outputs. The second network receives first-stage logits and probabilities, with entropy and spectral contrast driving class-specific correction routing. This candidate reuses the already examined benchmark split.

Run after train_map.py:

```powershell
python train_boosted_hybrid.py path/to/rasters results
```

The boosted_base and boosted_spatial_hybrid folders contain their own year maps, area tables, transitions and class-level results. When handing off maps or reporting scores, keep the model folder and corresponding row of final_model_results.csv together. The first-stage XGBoost implementation is an established learner. The project-specific components are the mask-aware multiscale input, spatial out-of-fold connection and context-routed correction.

## Observed results

The boosted spatial hybrid reached 86.90% overall accuracy, 87.48% balanced accuracy and 0.8599 macro-F1 on the same 298,340 held-out labels. The boosted base without the custom correction reached 87.02% OA, 87.11% balanced accuracy and 0.8607 macro-F1. The new all-neural hybrid reached 84.70% OA and 0.8326 macro-F1. The earlier three-index hybrid reached 78.26% OA and 0.7684 macro-F1. The boosted spatial variant clears the 85% observed OA target. Its correction improves observed balanced accuracy over the boosted base, with slightly lower OA and macro-F1. Paired block intervals are saved in results/paired_block_intervals.csv. These are comparisons on the reused split, and should be reported accordingly.

## Component ablations on the multiscale benchmark

Run after both training scripts:

```powershell
python run_ablation.py path/to/rasters results
```

results/multiscale_ablation.csv reports 13 rows on identical 298,340 held-out pixels. The saved full predictions were reproduced before running the comparisons. Both versions have a full-model baseline, a first-stage-only bypass and three inference-only mean masks. The boosted version also includes three controlled Stage 2 refits with the first stage, spatial folds, and correction strength fixed. Masking or removing explicit logits and probabilities leaves the additive Stage 1 margin in place. Removing the Stage 2 contrast does not remove upstream multiscale features.

For the boosted hybrid, retraining without the Stage 2 class weights raised OA from 86.90% to 87.49% and macro-F1 from 0.8599 to 0.8654, while reducing balanced accuracy from 87.48% to 87.05%. The originally reported balanced hybrid remains the portal model. The unweighted residual variant is an ablation result on a reused evaluation split and has no exported maps or checkpoint. The boosted Stage 1 alone had higher OA and marginally higher macro-F1 than the balanced hybrid, and lower balanced accuracy. A fresh, locked hold-out is needed before selecting a final configuration from these ablations.

The neural pair uses two project-specific architectures (84.70% OA). The boosted pair meets the 85% OA target but combines an established first-stage learner with the custom residual network. Worldwide architectural priority has not been established.
