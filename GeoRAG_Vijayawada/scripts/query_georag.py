"""Run an offline hybrid search, optionally combine with GIS measurements."""
import argparse,json,sys
from rag_core import Retriever,sample_gis,make_prompt
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('question')
    p.add_argument('--top-k',type=int,default=5)
    p.add_argument('--lat',type=float);p.add_argument('--lon',type=float)
    p.add_argument('--format',choices=['text','json','prompt'],default='text')
    a=p.parse_args()
    if (a.lat is None)!=(a.lon is None):p.error('Supply both --lat and --lon, or neither.')
    gis=sample_gis(a.lat,a.lon) if a.lat is not None else None
    results=Retriever().search(a.question,a.top_k)
    if a.format=='prompt':print(make_prompt(a.question,results,gis))
    elif a.format=='json':print(json.dumps({'question':a.question,'gis':gis,'results':results},indent=2,ensure_ascii=False))
    else:
        if gis:print(json.dumps(gis,indent=2,ensure_ascii=False))
        print('Retrieved evidence (not a legal decision):')
        for i,r in enumerate(results,1):
            print(f"\n[{i}] {r['title']} | PDF page {r['page']} | {r['date']} | {r['extraction']}\n{r['url']}\n{r['text']}")
        print('\nNote: Check official certified boundaries, applicable zoning, later amendments and original PDF pages (especially OCR).')
if __name__=='__main__':main()
