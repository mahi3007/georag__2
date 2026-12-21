"""Local all-MiniLM-L6-v2 ONNX embedding and FAISS/FTS retrieval.
No account/API key required; the bundled model runs on CPU."""
from pathlib import Path
import json, re, sqlite3
import numpy as np
import faiss, onnxruntime as ort
from tokenizers import Tokenizer
ROOT=Path(__file__).resolve().parents[1]
RAG=ROOT/'rag'
class Embedder:
    def __init__(self,model_dir=RAG/'model',threads=2):
        self.tk=Tokenizer.from_file(str(model_dir/'tokenizer.json'))
        self.tk.enable_truncation(max_length=256)
        self.tk.enable_padding(pad_id=0,pad_token='[PAD]')
        cfg=ort.SessionOptions();cfg.intra_op_num_threads=threads;cfg.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(model_dir/'model.onnx'),sess_options=cfg,providers=['CPUExecutionProvider'])
    def encode(self,texts,batch_size=32):
        rows=[]
        for i in range(0,len(texts),batch_size):
            e=self.tk.encode_batch(texts[i:i+batch_size])
            ids=np.array([x.ids for x in e],dtype=np.int64)
            mask=np.array([x.attention_mask for x in e],dtype=np.int64)
            typ=np.array([x.type_ids for x in e],dtype=np.int64)
            y=self.session.run(None,{'input_ids':ids,'attention_mask':mask,'token_type_ids':typ})[0]
            pooled=(y*mask[:,:,None]).sum(1)/np.maximum(mask.sum(1)[:,None],1)
            pooled=pooled/np.maximum(np.linalg.norm(pooled,axis=1,keepdims=True),1e-12)
            rows.append(pooled.astype(np.float32))
        return np.ascontiguousarray(np.concatenate(rows,axis=0),dtype=np.float32)
class Retriever:
    def __init__(self,root=RAG):
        self.root=Path(root)
        self.index=faiss.read_index(str(self.root/'index.faiss'))
        self.rows=[json.loads(line) for line in (self.root/'chunks.jsonl').read_text(encoding='utf-8').splitlines()]
        assert self.index.ntotal==len(self.rows)
        self.model=Embedder(self.root/'model')
    def search(self,question,k=5):
        if not question.strip():raise ValueError('Enter a question')
        k=max(1,min(int(k),30))
        q=self.model.encode([question])
        sims,ids=self.index.search(q,min(60,len(self.rows)))
        rank={int(idx):1.0/(60+r) for r,idx in enumerate(ids[0],1) if idx>=0}
        dense={int(idx):float(val) for idx,val in zip(ids[0],sims[0]) if idx>=0}
        stop=set('a an the what how where is are of for to and or in on can could should must do does which me about with please tell this that from by be it any use'.split())
        terms=list(dict.fromkeys(w.lower() for w in re.findall(r'[A-Za-z0-9]+',question) if len(w)>1 and w.lower() not in stop))[:12]
        if terms:
            fts=' OR '.join('"'+w+'"' for w in terms)
            conn=sqlite3.connect(self.root/'knowledge_base.sqlite3')
            try:
                hits=conn.execute('SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 60',(fts,)).fetchall()
            finally:
                conn.close()
            for r,(i,) in enumerate(hits,1):rank[i]=rank.get(i,0)+.8/(60+r)
        results=[]; seen=set(); per_doc={}
        ranked=sorted(rank,key=rank.get,reverse=True)
        # Diversify the first pass so one guidance document does not hide relevant
        # acts/rules, even where the guidance has more repeated terminology.
        for max_per_doc in (2,k):
            for i in ranked:
                item=self.rows[i]; f=item['file']; key=(f,item['page'])
                if key in seen or per_doc.get(f,0)>=max_per_doc:continue
                seen.add(key); per_doc[f]=per_doc.get(f,0)+1
                results.append(dict(item,score=round(rank[i],6),semantic_similarity=round(dense.get(i,float('nan')),5) if i in dense else None))
                if len(results)==k:return results
        return results

def sample_gis(lat,lon,root=ROOT/'gis'):
    import rasterio
    from rasterio.warp import transform
    x,y=transform('EPSG:4326','EPSG:32644',[lon],[lat])
    measurements={}
    for folder in ('rasters','constraints'):
        for p in sorted((root/folder).glob('*.tif')):
            with rasterio.open(p) as ds:
                if not (ds.bounds.left<=x[0]<ds.bounds.right and ds.bounds.bottom<y[0]<=ds.bounds.top):
                    raise ValueError('Location is outside the packaged Vijayawada study extent.')
                v=float(next(ds.sample([(x[0],y[0])]))[0])
                is_nd = (not np.isfinite(v)) or (ds.nodata is not None and np.isfinite(ds.nodata) and v==ds.nodata)
                measurements[p.stem]=None if is_nd else round(v,3)
    return {'longitude':lon,'latitude':lat,'grid_crs':'EPSG:32644','measurements':measurements,'warning':'Demo proxy measures only; 30 m data are not official FTL, road right-of-way, notified wetland or legal parcel boundaries.'}

def make_prompt(question,results,gis=None):
    context=[]
    for i,r in enumerate(results,1):
        context.append(f"[{i}] {r['title']} | PDF page {r['page']} | {r['date']} | {r['document_type']} | {r['url']} | extraction: {r['extraction']}\n{r['text']}")
    return ("You are GeoRAG, an academic decision-support assistant. Use the retrieved evidence only; "
      "cite source title, PDF page number and URL. Distinguish government acts/rules from plans and guidance. "
      "Check later amendments before describing current law. The collection is not exhaustive, not consolidated "
      "to the current date, and lacks statutory parcel-level zoning/FTL. Treat OCR numbers as requiring checking of original page. "
      "Do not issue legal approvals or treat proximity/slope screens as regulatory boundaries. "
      "If applicability, boundaries or latest rule are uncertain, say what authoritative record is required.\n\n"
      "Question: "+question+"\n\nGIS measurements (if supplied): "+json.dumps(gis,ensure_ascii=False)+"\n\nRetrieved evidence:\n"+'\n\n'.join(context))
