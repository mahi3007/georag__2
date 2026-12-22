"""Frozen official Prithvi 300M with a trained Vijayawada classification head."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import Resampling, reproject, transform
from scipy.ndimage import uniform_filter
from sklearn.metrics import accuracy_score, balanced_accuracy_score, cohen_kappa_score, f1_score
import torch
from torch import nn
from prithvi_model import PrithviLULC

YEARS = (2015, 2020, 2025)
NAMES = ["Built-up", "Vegetation", "Water", "Open Land"]
SIZE = 32


def load_rasters(root):
    images, labels, good = [], [], []
    for y in YEARS:
        with rasterio.open(root / f"Vijayawada_Landsat_{y}.tif") as src:
            profile = src.profile
            assert tuple(n.lower() for n in src.descriptions[:6]) == ("blue","green","red","nir","swir1","swir2")
            z = src.read([1,2,3,4,5,6],masked=True).filled(np.nan).astype(np.float32)
        valid = np.isfinite(z).all(0)
        available = valid & (uniform_filter(valid.astype(np.float32),size=SIZE,mode="constant") >= .85)
        available[:16]=False
        available[-16:]=False
        available[:,:16]=False
        available[:,-16:]=False
        with rasterio.open(root / f"Vijayawada_LandUse_Labels_{y}.tif") as src:
            target = np.zeros(valid.shape,np.uint8)
            reproject(src.read(1),target,src_transform=src.transform,src_crs=src.crs,
                      dst_transform=profile["transform"],dst_crs=profile["crs"],resampling=Resampling.nearest)
        images.append(z)
        labels.append(target)
        good.append(available)
    return np.stack(images),np.stack(labels),np.stack(good),profile


def encode(model, images, coords):
    batches=[]
    with torch.no_grad():
        for start in range(0,len(coords),64):
            selection=coords[start:start+64]
            patches=np.stack([images[t,:,r-16:r+16,c-16:c+16] for t,r,c in selection])
            patches=np.nan_to_num(patches*10000,nan=.0001,posinf=.0001,neginf=.0001)
            x=torch.from_numpy(patches).cuda().unsqueeze(2)
            x=(x-model.prithvi_mean)/model.prithvi_std
            batches.append(model._backbone_tokens(x,SIZE).mean(1).cpu())
    return torch.cat(batches)


def measure(y,p):
    return dict(oa=accuracy_score(y,p),balanced_accuracy=balanced_accuracy_score(y,p),
                macro_f1=f1_score(y,p,average="macro"),kappa=cohen_kappa_score(y,p))


def main(root,benchmark,out):
    if not torch.cuda.is_available():
        raise RuntimeError("Enable a CUDA GPU runtime before starting.")
    torch.manual_seed(42)
    rng=np.random.default_rng(42)
    images,labels,good,profile=load_rasters(root)
    r,c=np.indices(labels.shape[1:])
    lon,lat=rasterio.transform.xy(profile["transform"],r.ravel(),c.ravel())
    east,_=transform(profile["crs"],"EPSG:32644",lon,lat)
    strip=(np.floor(np.asarray(east)/1000).astype(int)%12).reshape(r.shape)
    eligible=good & np.isin(labels,[1,2,3,4])
    train=np.argwhere(eligible & np.isin(strip,[0,1,2,3]))
    val=np.argwhere(eligible & (strip==5))
    train=train[np.sort(rng.choice(len(train),16000,replace=False))]
    val=val[np.sort(rng.choice(len(val),5000,replace=False))]
    compare=pd.read_csv(benchmark)
    test=np.column_stack([compare.year.map(dict(zip(YEARS,range(3)))),compare.row,compare.col]).astype(int)
    assert np.array_equal(labels[tuple(test.T)],compare.reference.to_numpy())
    assert good[tuple(test.T)].all() and np.isin(strip[test[:,1],test[:,2]],[7,8,9,10]).all()
    label=lambda rows: torch.tensor(labels[tuple(rows.T)].astype(np.int64)-1)
    out.mkdir(exist_ok=True,parents=True)
    model=PrithviLULC(num_frames=1,variant="300",pretrained=True,patch_size=SIZE,frozen_backbone=True).cuda().eval()
    train_x,val_x,test_x=[encode(model,images,rows) for rows in (train,val,test)]
    train_y=label(train)
    weights=torch.sqrt(len(train)/(4*torch.bincount(train_y,minlength=4).float()))
    head=model.head.cpu()
    optimizer=torch.optim.AdamW(head.parameters(),lr=.002,weight_decay=.001)
    loss=nn.CrossEntropyLoss(weight=weights,label_smoothing=.02)
    best=-1.
    for epoch in range(15):
        head.train()
        for batch in torch.randperm(len(train)).split(256):
            optimizer.zero_grad()
            error=loss(head(train_x[batch]),train_y[batch])
            error.backward()
            optimizer.step()
        head.eval()
        with torch.no_grad():
            value=measure(label(val).numpy(),head(val_x).argmax(1).numpy())["macro_f1"]
        if value>best:
            best=value
            params={k:v.detach().clone() for k,v in head.state_dict().items()}
    head.load_state_dict(params)
    with torch.no_grad():
        test_pred=head(test_x).argmax(1).numpy()+1
    compare["prithvi_300m"]=test_pred
    compare.to_csv(out/"predictions.csv",index=False)
    results={"prithvi_300m_frozen_backbone":measure(compare.reference,test_pred),
             "temporal_hybrid_same_pixels":measure(compare.reference,compare.temporal_residual_hybrid),
             "test_samples":len(test),"best_validation_macro_f1":best}
    (out/"metrics.json").write_text(json.dumps(results,indent=2))
    torch.save(dict(head_state_dict=params,backbone="prithvi_eo_v2_300",frames=1,patch_size=SIZE,
                    class_names=NAMES),out/"prithvi_300m_head.pt")
    print(json.dumps(results,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for key in ("rasters","benchmark","output"):
        parser.add_argument(key,type=Path)
    args=parser.parse_args()
    main(args.rasters,args.benchmark,args.output)
