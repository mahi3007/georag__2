"""Train the repository DLA-LViT on real Vijayawada spatial patches."""
import argparse
import copy
from pathlib import Path
import json

import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import transform, reproject, Resampling
from scipy.ndimage import uniform_filter
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score, cohen_kappa_score
import torch
from torch.utils.data import Dataset, DataLoader
from dla_model import DualLevelAttentionLViT

YEARS = (2015, 2020, 2025)
SIZE = 32
CONFIG = dict(img_size=SIZE, in_chans=9, dims=(16, 24, 32, 48), depths=(1, 1, 1, 1),
              heads=(1, 2, 2, 4), sr_ratios=(2, 2, 1, 1))
LABELS = ["Built-up", "Vegetation", "Water", "Open Land"]


class Patches(Dataset):
    def __init__(self, grid, coords, labels, mean, std):
        self.grid, self.coords, self.labels = grid, coords, labels
        self.mean, self.std = mean[:, None, None], std[:, None, None]

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, index):
        year, row, col = self.coords[index]
        half = SIZE // 2
        patch = self.grid[year, :, row-half:row+half, col-half:col+half]
        patch = (patch-self.mean)/self.std
        return np.nan_to_num(patch, nan=0., posinf=0., neginf=0.).astype(np.float32), int(self.labels[index])


def inputs(root):
    grids, labels, good = [], [], []
    for year in YEARS:
        with rasterio.open(root/f"Vijayawada_Indices_{year}.tif") as src:
            profile = src.profile
            indices = src.read(masked=True).filled(np.nan)
        with rasterio.open(root/f"Vijayawada_Landsat_{year}.tif") as src:
            assert src.transform == profile["transform"] and src.crs == profile["crs"]
            bands = src.read([1,2,3,4,5,6], masked=True).filled(np.nan).astype(np.float32)
        z = np.concatenate([indices,bands])
        valid = np.isfinite(z).all(0)
        support = uniform_filter(valid.astype(np.float32),size=SIZE,mode="constant")
        support[:16]=0
        support[-16:]=0
        support[:,:16]=0
        support[:,-16:]=0
        good.append(valid & (support>=.85))
        grids.append(z)
        with rasterio.open(root/f"Vijayawada_LandUse_Labels_{year}.tif") as src:
            target = np.zeros(z.shape[1:],np.uint8)
            reproject(src.read(1),target,src_transform=src.transform,src_crs=src.crs,
                      dst_transform=profile["transform"],dst_crs=profile["crs"],resampling=Resampling.nearest)
            labels.append(target)
    return np.stack(grids),np.stack(labels),np.stack(good),profile


def predict(model, loader):
    model.eval()
    pred = []
    with torch.inference_mode():
        for x,_ in loader:
            pred.append(model(x).argmax(1).numpy())
    return np.concatenate(pred)


def metrics(y,p):
    return dict(oa=accuracy_score(y,p),balanced_accuracy=balanced_accuracy_score(y,p),
                macro_f1=f1_score(y,p,average="macro"),kappa=cohen_kappa_score(y,p))


def run(a):
    torch.manual_seed(42)
    torch.set_num_threads(4)
    rng=np.random.default_rng(42)
    a.output.mkdir(parents=True,exist_ok=True)
    grids, labels, good, profile=inputs(a.rasters)
    rr,cc=np.indices(labels.shape[1:])
    lon,lat=rasterio.transform.xy(profile["transform"],rr.ravel(),cc.ravel())
    e,_=transform(profile["crs"],"EPSG:32644",lon,lat)
    strip=(np.floor(np.asarray(e)/1000).astype(int)%12).reshape(rr.shape)
    eligible=good & np.isin(labels,[1,2,3,4])
    train=np.argwhere(eligible & np.isin(strip,[0,1,2,3]))
    val=np.argwhere(eligible & (strip==5))
    train=train[np.sort(rng.choice(len(train),min(a.train_size,len(train)),replace=False))]
    val=val[np.sort(rng.choice(len(val),min(5000,len(val)),replace=False))]
    previous=pd.read_csv(a.reference)
    year=previous.year.map(dict(zip(YEARS,range(3)))).to_numpy()
    loc=(year,previous.row.to_numpy(),previous.col.to_numpy())
    assert np.array_equal(labels[loc],previous.reference.to_numpy())
    use=previous.loc[good[loc]].reset_index(drop=True)
    use=use.iloc[np.sort(rng.choice(len(use),min(a.test_size,len(use)),replace=False))].copy()
    test=np.column_stack([use.year.map(dict(zip(YEARS,range(3)))),use.row,use.col]).astype(int)
    lookup=lambda v: labels[tuple(v.T)].astype(int)-1
    centers=grids[train[:,0],:,train[:,1],train[:,2]]
    mean,std=centers.mean(0),centers.std(0)+1e-6
    loaders=[DataLoader(Patches(grids,p,lookup(p),mean,std),batch_size=96,shuffle=i==0)
             for i,p in enumerate([train,val,test])]
    model=DualLevelAttentionLViT(**CONFIG)
    optimizer=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.0005)
    weight=torch.tensor(np.sqrt(len(train)/(4*np.bincount(lookup(train),minlength=4))),dtype=torch.float32)
    loss=torch.nn.CrossEntropyLoss(weight=weight,label_smoothing=.02)
    best=-1
    history=[]
    print(f"Real patch samples: train={len(train)} validation={len(val)} test={len(test)}",flush=True)
    for epoch in range(a.epochs):
        model.train()
        for x,y in loaders[0]:
            optimizer.zero_grad(set_to_none=True)
            error=loss(model(x),y)
            error.backward()
            optimizer.step()
        result=metrics(lookup(val),predict(model,loaders[1]))
        history.append(dict(epoch=epoch+1,**result))
        print(epoch+1,result,flush=True)
        if result["macro_f1"]>best:
            best=result["macro_f1"]
            selected=epoch+1
            state=copy.deepcopy(model.state_dict())
    model.load_state_dict(state)
    prediction=predict(model,loaders[2])
    use["dla_lvit"]=prediction+1
    use.to_csv(a.output/"test_predictions.csv",index=False)
    result={"dla_lvit_compact":metrics(lookup(test),prediction),
            "temporal_hybrid_on_same_pixels":metrics(lookup(test),use.temporal_residual_hybrid.to_numpy()-1)}
    torch.save(dict(state_dict=state,config=CONFIG,normalization_mean=mean.tolist(),
                    normalization_std=std.tolist(),class_names=LABELS),a.output/"dla_lvit_compact.pt")
    (a.output/"metrics.json").write_text(json.dumps(dict(results=result,validation=history,best_epoch=selected,
                        train_samples=len(train),validation_samples=len(val),test_samples=len(test)),indent=2))
    print(json.dumps(result,indent=2),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for key in ("rasters","reference","output"):
        parser.add_argument(key,type=Path)
    parser.add_argument("--epochs",type=int,default=5)
    parser.add_argument("--train-size",type=int,default=16000)
    parser.add_argument("--test-size",type=int,default=20000)
    run(parser.parse_args())
