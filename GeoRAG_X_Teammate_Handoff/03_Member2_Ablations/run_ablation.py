"""Component ablations on the existing Vijayawada spatial benchmark."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import transform
from scipy.special import softmax
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler
from sklearn.utils.class_weight import compute_sample_weight
from xgboost import XGBClassifier

from custom_models import ContextRoutedResidualClassifier, SpectralGatedClassifier, train
from train_boosted_hybrid import CORRECTION_STRENGTH, boosted
from train_map import YEARS, nodes, read_grids, scores


def checkpoint(path):
    with np.load(path) as file:
        params = [file[f"arr_{i}"] for i in range(len(file.files) - 2)]
        return params, file["mean"], file["scale"]


def run(rasters, outputs):
    spectra, label, contrast, profile = read_grids(rasters)
    valid = np.isfinite(spectra).all(axis=-1) & np.isin(label, [1, 2, 3, 4])
    yr, row, col = np.where(valid)
    x, c, y = spectra[valid], contrast[valid], label[valid].astype(int)-1
    del spectra, contrast
    rr, cc = np.indices(label.shape[1:])
    lon, lat = rasterio.transform.xy(profile["transform"], rr.ravel(), cc.ravel())
    east, north = transform(profile["crs"], "EPSG:32644", lon, lat)
    e = np.floor(np.asarray(east).reshape(rr.shape)[row,col]/1000).astype(int)
    n = np.floor(np.asarray(north).reshape(rr.shape)[row,col]/1000).astype(int)
    block = e*10000+n
    pool = np.flatnonzero(np.isin(e%12,[0,1,2,3,4,5]))
    fit = np.sort(np.random.default_rng(42).choice(pool,min(150000,len(pool)),replace=False))
    test = np.flatnonzero(np.isin(e%12,[7,8,9,10]))
    old = pd.read_csv(outputs/"held_out_predictions.csv")
    assert np.array_equal(old[["year","row","col","reference"]].to_numpy(),
                          np.column_stack((np.asarray(YEARS)[yr[test]],row[test],col[test],y[test]+1)))
    assert len(np.unique(block[test])) == 113 and not set(block[fit]) & set(block[test])
    comparisons = []

    def add(name, variant, method, prediction):
        comparisons.append([name,variant,method,*scores(y[test],prediction)])

    def downstream(model, path, features, baseline, scale):
        params, mean, std = checkpoint(path)
        delta = model.forward(((features-mean)/std).astype(np.float32),params)[0]
        return (baseline+scale*delta).argmax(1)

    stage1, mean, std = checkpoint(outputs/"stage_one.npz")
    stage = SpectralGatedClassifier(48).forward(((x[test]-mean)/std).astype(np.float32),stage1)[0]
    model = ContextRoutedResidualClassifier(48)
    for name, logits, file, strength, stage_col, hybrid_col in [
        ("custom_neural_hybrid",stage,"stage_two.npz",1,"custom_stage_one","custom_hybrid"),
        ("boosted_spatial_hybrid",None,"boosted_stage_two.npz",CORRECTION_STRENGTH,
         "same_feature_xgboost","boosted_spatial_hybrid")
    ]:
        if logits is None:
            base = XGBClassifier()
            base.load_model(outputs/"boosted_stage_one.json")
            logits = base.predict(x[test],output_margin=True)
        features = nodes(x[test],c[test],logits)
        full = downstream(model,outputs/file,features,logits,strength)
        assert np.array_equal(full+1,old[hybrid_col].to_numpy())
        assert np.array_equal(logits.argmax(1)+1,old[stage_col].to_numpy())
        add(name,"full","saved benchmark",full)
        add(name,"remove entire residual stage","component bypass",logits.argmax(1))
        for start,end,title in [(x.shape[1],x.shape[1]+8,"mask explicit logits and probabilities"),
                                (-4,-1,"mask local contrast"),
                                (-1,None,"mask entropy")]:
            masked = features.copy()
            _, center, _ = checkpoint(outputs/file)
            masked[:,start:end] = center[start:end]
            predict = downstream(model,outputs/file,masked,logits,strength)
            add(name,title,"inference-only mean mask",predict)

    oof=np.empty((len(fit),4),np.float32)
    for a,b in GroupKFold(3).split(x[fit],y[fit],block[fit]):
        oof[b]=boosted(x,y,fit[a]).predict(x[fit[b]],output_margin=True)
    print("Cross-fit margins regenerated; starting matched residual retraining",flush=True)
    train_inputs=nodes(x[fit],c[fit],oof)
    test_inputs=nodes(x[test],c[test],logits)
    weights=compute_sample_weight("balanced",y[fit])
    variants = [
        ("retrain residual without local contrast",slice(-4,-1),weights),
        ("retrain residual without Stage 1 explicit logits and probabilities",slice(x.shape[1],x.shape[1]+8),weights),
        ("retrain residual without Stage 2 balancing",None,np.ones(len(fit))),
    ]
    for name, channels, weight in variants:
        train_x,test_x=train_inputs.copy(),test_inputs.copy()
        if channels is not None:
            train_x[:,channels]=0
            test_x[:,channels]=0
        scaler=StandardScaler().fit(train_x)
        params=train(model,scaler.transform(train_x),y[fit],weight,offset=oof,epochs=24)
        delta=model.forward(scaler.transform(test_x).astype(np.float32),params)[0]
        add("boosted_spatial_hybrid",name,"retrained Stage 2; fixed Stage 1", (logits+CORRECTION_STRENGTH*delta).argmax(1))
        print(name,flush=True)
    table=pd.DataFrame(comparisons,columns=["model","variant","method","OA","Balanced accuracy","Macro F1","Kappa"])
    full=table.loc[table.variant.eq("full")].set_index("model")["Macro F1"]
    table["Macro F1 delta vs full"]=table["Macro F1"]-table.model.map(full)
    table.to_csv(outputs/"multiscale_ablation.csv",index=False)
    print(table.to_string(index=False),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("rasters",type=Path)
    parser.add_argument("outputs",type=Path)
    args=parser.parse_args()
    run(args.rasters,args.outputs)
