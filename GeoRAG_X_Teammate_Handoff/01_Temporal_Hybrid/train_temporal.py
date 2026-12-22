"""Retrospective temporal-feature hybrid on the existing spatial benchmark."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import rasterio.transform
from rasterio.warp import transform, reproject, Resampling
from scipy.ndimage import uniform_filter
from sklearn.metrics import confusion_matrix
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler
from sklearn.utils.class_weight import compute_sample_weight
from xgboost import XGBClassifier

from custom_models import ContextRoutedResidualClassifier, train
from train_map import YEARS, NAMES, NODATA, changes, nodes, read_grids, scores, write_map


def temporal_features(grids, profile, factors):
    parts = []
    for name in ("elevation", "slope", "population_density"):
        factor_path = factors / (name + ".tif")
        if not factor_path.exists():
            raise FileNotFoundError(f"Required factor raster not found: {factor_path}")
        target = np.full(grids.shape[1:3], np.nan, dtype=np.float32)
        with rasterio.open(factor_path) as ds:
            reproject(rasterio.band(ds,1),target,src_nodata=ds.nodata,dst_nodata=np.nan,
                      dst_transform=profile["transform"],dst_crs=profile["crs"],resampling=Resampling.nearest)
        parts.append(target)
    aux = np.stack(parts,axis=-1)
    central = grids[..., :9]
    complete = np.isfinite(central).all(-1)
    # Mean of each-date valid observations and local class-independent image statistics.
    den = complete.sum(0)[..., None]
    masked_central = np.where(complete[..., None], central, 0.0).astype(np.float32)
    average = np.divide(
        masked_central.sum(0),
        den,
        out=np.full(central.shape[1:], np.nan, dtype=np.float32),
        where=den > 0,
    )
    context = []
    for j in range(len(YEARS)):
        present = complete[j]
        texture = []
        for scale in (15, 31):
            support = uniform_filter(present.astype(np.float32), size=scale, mode="constant")
            for band in (0,1,2,6,7):
                image=central[j,...,band]
                total=uniform_filter(np.where(present,image,0),size=scale,mode="constant")
                texture.append(np.divide(total,support,out=np.full(total.shape,np.nan,dtype=np.float32),where=support>1e-6))
        neighbors = [central[k,...,:3] - central[j,...,:3] for k in range(len(YEARS)) if k!=j]
        context.append(np.concatenate([aux,average,*neighbors,np.stack(texture,axis=-1),
                                        complete.transpose(1,2,0),np.full((*present.shape,1),j,dtype=np.float32)],axis=-1))
    return np.stack(context)


def boosted(x,y,rows):
    # Soften inverse-frequency weights to retain sensitivity to rare classes without forcing uniform priors.
    weight = np.sqrt(compute_sample_weight("balanced", y[rows]))
    model = XGBClassifier(n_estimators=240,max_depth=7,learning_rate=.09,min_child_weight=6,
                          subsample=.85,colsample_bytree=.78,max_bin=128,n_jobs=5,random_state=42)
    model.fit(x[rows],y[rows],sample_weight=weight)
    return model


def run(root, factors, output, reference):
    output.mkdir(parents=True,exist_ok=True)
    grids,label,contrast,profile=read_grids(root)
    extra=temporal_features(grids,profile,factors)
    valid=np.isfinite(grids[...,0])
    known=valid & np.isin(label,[1,2,3,4])
    yr,row,col=np.where(known)
    x=np.column_stack((grids[known],extra[known]))
    c=contrast[known]
    y=label[known].astype(int)-1
    rr,cc=np.indices(label.shape[1:])
    lon,lat=rasterio.transform.xy(profile["transform"],rr.ravel(),cc.ravel())
    east,north=transform(profile["crs"],"EPSG:32644",lon,lat)
    e=np.floor(np.asarray(east).reshape(rr.shape)[row,col]/1000).astype(np.int64)
    n=np.floor(np.asarray(north).reshape(rr.shape)[row,col]/1000).astype(np.int64)
    groups=e*100_000+n
    pool=np.flatnonzero(np.isin(e%12,[0,1,2,3,4,5]))
    held=np.flatnonzero(np.isin(e%12,[7,8,9,10]))
    if len(pool) == 0 or len(held) == 0:
        raise ValueError(f"Empty spatial split: pool={len(pool)}, held={len(held)}")
    if not Path(reference).exists():
        raise FileNotFoundError(f"Reference predictions CSV not found: {reference}")
    old=pd.read_csv(reference)
    if not np.array_equal(old[["year","row","col","reference"]].to_numpy(),
                          np.column_stack((np.asarray(YEARS)[yr[held]],row[held],col[held],y[held]+1))):
        raise ValueError("Held-out prediction coordinates or labels do not match reference CSV")
    if set(groups[pool]) & set(groups[held]):
        raise ValueError("Spatial leakage detected: training and held-out blocks overlap")
    fit=np.sort(np.random.default_rng(91).choice(pool,min(220000,len(pool)),replace=False))
    print(f"Training: {len(fit):,}; held-out: {len(held):,}",flush=True)
    if len(np.unique(groups[fit])) < 3:
        raise ValueError("At least 3 unique spatial blocks are required for 3-fold GroupKFold")
    oof=np.empty((len(fit),4),np.float32)
    for i,(a,b) in enumerate(GroupKFold(3).split(x[fit],y[fit],groups[fit]),1):
        oof[b]=boosted(x,y,fit[a]).predict(x[fit[b]],output_margin=True)
        print(f"Cross-fitting fold {i}/3",flush=True)
    stage=boosted(x,y,fit)
    stage.save_model(output/"temporal_stage_one.json")
    # Use stable current-year features in second stage. Temporal context also reaches it through Stage 1 margins.
    width=grids.shape[-1]
    train_nodes=nodes(x[fit,:width],c[fit],oof)
    scale=StandardScaler().fit(train_nodes)
    correction=ContextRoutedResidualClassifier(48)
    weights=np.sqrt(compute_sample_weight("balanced",y[fit]))
    params=train(correction,scale.transform(train_nodes),y[fit],weights,offset=oof,epochs=18)
    np.savez(output/"temporal_stage_two.npz",*params,mean=scale.mean_,scale=scale.scale_)
    print("Both stages trained",flush=True)

    def predict(features,context):
        margins=stage.predict(features,output_margin=True)
        z=scale.transform(nodes(features[:,:width],context,margins)).astype(np.float32)
        delta=correction.forward(z,params)[0]
        return margins.argmax(1),(margins+.25*delta).argmax(1)

    single,hybrid=predict(x[held],c[held])
    if "boosted_spatial_hybrid" not in old.columns:
        raise ValueError(f"Reference CSV is missing 'boosted_spatial_hybrid' column: {reference}")
    preds = {
        "previous_multiscale_hybrid": np.asarray(old["boosted_spatial_hybrid"], dtype=np.int64) - 1,
        "temporal_stage_one": single,
        "temporal_residual_hybrid": hybrid,
    }
    table=pd.DataFrame({k:scores(y[held],v) for k,v in preds.items()},
                       index=["OA","Balanced accuracy","Macro F1","Kappa"]).T
    table.to_csv(output/"comparison.csv",index_label="model")
    old["temporal_stage_one"]=single+1
    old["temporal_residual_hybrid"]=hybrid+1
    old.to_csv(output/"held_out_predictions.csv",index=False)
    print(table.to_string(),flush=True)
    maps=[np.full(label.shape,NODATA,dtype=np.uint8) for _ in range(2)]
    for i,year in enumerate(YEARS):
        v=valid[i]
        features=np.column_stack((grids[i][v],extra[i][v]))
        local=contrast[i][v]
        if len(features) == 0:
            continue
        chunks=[predict(features[j:j+32768],local[j:j+32768]) for j in range(0,len(features),32768)]
        subset=yr[held]==i
        for k,expected in enumerate((single,hybrid)):
            maps[k][i,v]=np.concatenate([part[k] for part in chunks])+1
            if not np.array_equal(maps[k][i,row[held][subset],col[held][subset]],expected[subset]+1):
                raise ValueError(f"Dense map predictions mismatch held-out predictions for year {year}")
    for name,m,values in zip(("temporal_stage_one","temporal_residual_hybrid"),maps,(single,hybrid)):
        folder=output/name
        folder.mkdir(parents=True,exist_ok=True)
        for year,raster in zip(YEARS,m):
            write_map(folder/f"lulc_{year}.tif",raster,profile)
        changes(m,profile,folder)
        cm=confusion_matrix(y[held],values,labels=np.arange(4))
        pd.DataFrame({"class_name":NAMES,"support":cm.sum(1),"recall":np.diag(cm)/cm.sum(1)}).to_csv(
            folder/"per_class.csv",index=False)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    for name in ("rasters","factors","output","reference"):
        ap.add_argument(name,type=Path)
    p=ap.parse_args()
    run(p.rasters,p.factors,p.output,p.reference)

