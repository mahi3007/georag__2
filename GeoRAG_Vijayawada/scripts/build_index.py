"""Build the local FAISS + SQLite knowledge base from source PDFs.
Run from the package root: python scripts/build_index.py.
Requires PyMuPDF, Tesseract OCR installed on PATH for scanned PDFs, and requirements.txt."""
import pathlib,re,json,csv,hashlib,sqlite3,subprocess,concurrent.futures,os,sys,time
import fitz
from tokenizers import Tokenizer
import numpy as np,faiss
from rag_core import Embedder,ROOT,RAG
from collections import Counter
DOC=ROOT/'documents'
meta=json.loads((DOC/'sources.json').read_text())
# Original 2017 building rules are retained as a source PDF; index consolidation through 2020
# and available dated amendments instead to avoid redundant/conflicting unchanged copies.
ARCHIVE={'AP_Building_Rules_GO119_2017.pdf':'Retained original; consolidated version indexed to minimize redundancy.',
         'APCRDA_Draft_Perspective_Plan_2050.pdf':'Map-only draft planning reference; not indexed as statutory text.'}
def clean(t):
    t=t.replace('\u00ad','').replace('\x00',' ').replace('\r','')
    t=re.sub(r'[^\S\n]+',' ',t)
    t=re.sub(r'\n{3,}','\n\n',t)
    return t.strip()
def english_count(t):return len(re.findall(r'\b[A-Za-z]{2,}\b',t))
def ocr(file,pnum):
    with fitz.open(file) as doc:
        page=doc[pnum]
        pix=page.get_pixmap(matrix=fitz.Matrix(2.3,2.3),colorspace=fitz.csGRAY,alpha=False)
        env=os.environ.copy();env['OMP_THREAD_LIMIT']='1'
        a=subprocess.run(['tesseract','stdin','stdout','-l','eng','--psm','6'],input=pix.tobytes('png'),capture_output=True,env=env,timeout=90)
        return clean(a.stdout.decode('utf-8','replace'))
def extract(d):
    fn=DOC/d['file'];pages=[];jobs=[]
    if d['file'] in ARCHIVE:return d, [], {'archived_reason':ARCHIVE[d['file']]}
    with fitz.open(fn) as doc:
        for i,p in enumerate(doc):
            t=clean(p.get_text('text',sort=True))
            # Exclude Hindi/other script portions; retain English legal text and references.
            if english_count(t)>=15:
                t='\n'.join(line for line in t.splitlines() if not re.search(r'[\u0900-\u097f\u0c00-\u0c7f]',line) or english_count(line)>=6)
                pages.append((i+1,t,'pdf_text'))
            elif len(t)<80:
                jobs.append(i)
    if jobs:
        print('OCR',d['file'],len(jobs),'pages',flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            for i,text in zip(jobs,ex.map(lambda i:ocr(fn,i),jobs)):
                if english_count(text)>=15:pages.append((i+1,text,'ocr_unverified'))
    pages.sort()
    return d,pages,{'pages_indexed':len(pages),'ocr_pages':sum(q=='ocr_unverified' for _,_,q in pages),'pages_excluded':d['pages']-len(pages)}
def main():
    chunk_tokenizer=Tokenizer.from_file(str(RAG/'model'/'tokenizer.json'))
    chunk_tokenizer.no_padding();chunk_tokenizer.no_truncation()
    rows=[]; report=[]; seen=set()
    # process each document sequentially (OCR workers parallel within each document)
    for d in meta:
        d,ps,stats=extract(d); n0=len(rows)
        for pnum,text,quality in ps:
            enc=chunk_tokenizer.encode(text,add_special_tokens=False)
            L=len(enc.ids); start=0
            while start<L:
                end=min(start+205,L)
                st,en=enc.offsets[start][0],enc.offsets[end-1][1]
                s=text[st:en].strip()
                key=hashlib.sha256(re.sub(r'\s+',' ',s.lower()).encode()).hexdigest()
                if english_count(s)>=12 and key not in seen:
                    seen.add(key)
                    row=dict(id=len(rows),file=d['file'],title=d['title'],date=d['date'],authority=d['authority'],document_type=d['document_type'],url=d['url']+f'#page={pnum}',page=pnum,extraction=quality,text=s)
                    rows.append(row)
                if end==L:break
                start=end-35
        report.append(dict(d,**stats,chunks=len(rows)-n0))
        print(d['file'],stats,'chunks',len(rows)-n0,flush=True)
    assert len(rows)>100
    with (RAG/'chunks.jsonl').open('w',encoding='utf-8') as f:
        for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    model=Embedder(threads=4)
    em=[]
    print('Embedding',len(rows),'chunks...',flush=True)
    for i in range(0,len(rows),128):
        z=model.encode([r['title']+'\n'+r['text'] for r in rows[i:i+128]],batch_size=32)
        em.append(z)
        if i%512==0:print('Embedded',min(i+128,len(rows)),'of',len(rows),flush=True)
    X=np.ascontiguousarray(np.concatenate(em),dtype=np.float32)
    assert X.shape==(len(rows),384) and np.isfinite(X).all()
    assert np.allclose(np.linalg.norm(X,axis=1),1,atol=1e-4)
    index=faiss.IndexFlatIP(384);index.add(X);faiss.write_index(index,str(RAG/'index.faiss'))
    db=RAG/'knowledge_base.sqlite3';db.unlink(missing_ok=True)
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE chunks (id INTEGER PRIMARY KEY, file TEXT, title TEXT, date TEXT, authority TEXT, document_type TEXT, url TEXT, page INTEGER, extraction TEXT, text TEXT)')
        c.execute('CREATE VIRTUAL TABLE chunks_fts USING fts5(title,text,content="chunks",content_rowid="id")')
        c.executemany('INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?)',[(r['id'],r['file'],r['title'],r['date'],r['authority'],r['document_type'],r['url'],r['page'],r['extraction'],r['text']) for r in rows])
        c.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild')")
        assert c.execute('SELECT count(*) FROM chunks').fetchone()[0]==len(rows)
        c.commit()
    D=faiss.read_index(str(RAG/'index.faiss'));assert D.ntotal==len(rows)
    (RAG/'index_manifest.json').write_text(json.dumps({'model':'sentence-transformers/all-MiniLM-L6-v2','model_file':'onnx/model_quint8_avx2.onnx','dimension':384,'distance':'cosine similarity via L2-normalized vectors, IndexFlatIP','indexed_chunks':len(rows),'source_documents':len(meta),'indexed_documents':sum(x['chunks']>0 for x in report),'chunking':'max 205 WordPiece tokens per PDF page; 35-token overlap; deduplicated normalized text; source title prepended before encoding','docs':report},indent=2),encoding='utf-8')
    print('COMPLETE',len(rows),'chunks in',sum(x['chunks']>0 for x in report),'documents',flush=True)
if __name__=='__main__':main()
