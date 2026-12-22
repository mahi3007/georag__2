"""Verify the three run artifacts and assemble same-pixel metrics."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import confusion_matrix
from dla_model import DualLevelAttentionLViT
from mts_model import MultiTemporalSwin
from swin_model import SwinLULC
from train_transformers import metrics

ROOT = Path(__file__).resolve().parent
models = [
    ("DLA-LViT compact","results","dla_lvit_compact","dla_lvit",DualLevelAttentionLViT),
    ("Swin compact","swin","swin_compact","swin",SwinLULC),
    ("MTS compact","mts","mts_compact","mts",MultiTemporalSwin)
]


def main():
    torch.set_num_threads(2)
    summary = []
    reference = None
    for name,folder,stem,column,factory in models:
        path=ROOT/folder
        rows=pd.read_csv(path/"test_predictions.csv")
        fields=["year","row","col","block","reference","temporal_residual_hybrid"]
        if reference is None:
            reference=rows[fields]
            summary.append(dict(model="Temporal residual hybrid",**metrics(rows.reference,rows.temporal_residual_hybrid)))
        else:
            pd.testing.assert_frame_equal(reference,rows[fields])
        result=metrics(rows.reference,rows[column])
        previous=json.loads((path/"metrics.json").read_text())["results"][stem]
        assert all(np.isclose(result[k],previous[k]) for k in result)
        summary.append(dict(model=name,**result))
        cm=confusion_matrix(rows.reference,rows[column],labels=[1,2,3,4])
        checkpoint=torch.load(path/(stem+".pt"),map_location="cpu",weights_only=True)
        model=factory(**checkpoint["config"])
        model.load_state_dict(checkpoint["state_dict"])
        model.eval()
        with torch.inference_mode():
            if column=="mts":
                output=model(torch.zeros((2,3,9,32,32)),torch.ones((2,3)))
            else:
                output=model(torch.zeros((2,9,32,32)))
        assert output.shape==(2,4) and torch.isfinite(output).all()
        pd.DataFrame(cm,index=checkpoint["class_names"],columns=checkpoint["class_names"]).to_csv(path/"confusion.csv")
        pd.DataFrame({"class_name":checkpoint["class_names"],"support":cm.sum(1),
                      "recall":np.diag(cm)/cm.sum(1)}).to_csv(path/"per_class.csv",index=False)
    table=pd.DataFrame(summary)
    table.to_csv(ROOT/"comparison.csv",index=False)
    print(table.to_string(index=False))


if __name__=="__main__":
    main()
