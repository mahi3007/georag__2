"""Quantitative RAG retrieval evaluation for GeoRAG-X (Dense vs FTS5 vs Hybrid).

Benchmarks the real indexed Vijayawada regulatory corpus (2,091 chunks across
18 PDFs) using 20 domain-specific questions mapped to expected authoritative
source documents derived from the corpus inventory (index_manifest.json).

Outputs: portal/data/rag_eval_report.json
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
RAG_SCRIPTS = ROOT / "GeoRAG_Vijayawada" / "scripts"
OUT_PATH = Path(__file__).resolve().parent / "data" / "rag_eval_report.json"

sys.path.insert(0, str(RAG_SCRIPTS))
from rag_core import Retriever  # noqa: E402

# 20 Vijayawada / APCRDA / Wetlands regulatory queries mapped to expected official PDF(s)
BENCHMARK: List[Tuple[str, Set[str]]] = [
    ("What is the buffer distance from a major river inside a local authority?", {"AP_Land_Development_GO275_2017.pdf", "AP_Building_Rules_Consolidated_to_2020.pdf"}),
    ("What activities are prohibited in notified wetlands under Rule 4?", {"Wetlands_Rules_2017.pdf", "Wetlands_Implementation_Guidelines_2020.pdf", "Wetlands_NPCA_Guidelines_2024.pdf"}),
    ("What are the requirements for minimum access road width in a layout?", {"AP_Land_Development_GO275_2017.pdf", "AP_Building_Rules_Consolidated_to_2020.pdf"}),
    ("How are land use and master plans prepared and approved in Andhra Pradesh?", {"AP_Master_Plan_Preparation_GO66_2023.pdf", "APCRDA_Act_2014.pdf"}),
    ("Which order restored APCRDA jurisdiction in 2024?", {"APCRDA_Jurisdiction_GO120_2024.pdf"}),
    ("What are the guidelines for self certified building permissions GO 120 2025?", {"AP_Self_Certification_GO120_2025.pdf"}),
    ("What did Act 11 of 2021 do to repeal decentralization and revive APCRDA?", {"APCRDA_Revival_Act_11_2021.pdf"}),
    ("What amendments were made to APCRDA Act 2014 by Act 13 of 2022?", {"APCRDA_Amendment_Act_13_2022.pdf"}),
    ("What is the applicability of land development rules GO 94 to APCRDA?", {"APCRDA_Applicability_GO94_2018.pdf"}),
    ("What are the open space and park area requirements for layout approval?", {"AP_Land_Development_GO275_2017.pdf"}),
    ("What parking requirements apply to multi-storey or commercial buildings?", {"AP_Building_Rules_Consolidated_to_2020.pdf", "AP_Building_Rules_Amendment_GO114_2025.pdf"}),
    ("What is the wetland authority composition and role under Wetlands Rules 2017?", {"Wetlands_Rules_2017.pdf", "Wetlands_Implementation_Guidelines_2020.pdf", "Wetlands_NPCA_Guidelines_2024.pdf"}),
    ("What guidance does the 2022 MoEFCC office memorandum give on wetland protection?", {"Wetlands_Protection_OM_2022.pdf"}),
    ("What are the NPCA 2024 funding and conservation guidelines for wetlands?", {"Wetlands_NPCA_Guidelines_2024.pdf"}),
    ("What setbacks and floor area rules apply to high-rise buildings?", {"AP_Building_Rules_Consolidated_to_2020.pdf", "AP_Building_Rules_Amendment_GO145_2023.pdf", "AP_Building_Rules_Amendment_GO4_2025.pdf"}),
    ("What are the TDR (Transferable Development Rights) provisions in AP Building Rules?", {"AP_Building_Rules_Consolidated_to_2020.pdf", "AP_Building_Rules_Amendment_GO175_2022.pdf", "AP_Building_Rules_Amendment_GO114_2025.pdf"}),
    ("What is the purpose of land pooling scheme under the APCRDA Act 2014?", {"APCRDA_Act_2014.pdf"}),
    ("What amendment was enacted by APCRDA Amendment Act No 1 of 2018?", {"APCRDA_Amendment_Act_1_2018.pdf"}),
    ("What rules govern rainwater harvesting and solar installations in AP buildings?", {"AP_Building_Rules_Consolidated_to_2020.pdf"}),
    ("What are the GIS mapping and baseline survey guidelines for Master Plan preparation?", {"AP_Master_Plan_Preparation_GO66_2023.pdf"}),
]

STOP = set("a an the what how where is are of for to and or in on can could should must do does which me about with please tell this that from by be it any use".split())


def search_dense(ret: Retriever, q: str, k: int = 5) -> List[str]:
    emb = ret.model.encode([q])
    _sims, ids = ret.index.search(emb, min(60, len(ret.rows)))
    files: List[str] = []
    seen_pages = set()
    for i in ids[0]:
        if i < 0:
            continue
        item = ret.rows[int(i)]
        key = (item["file"], item["page"])
        if key in seen_pages:
            continue
        seen_pages.add(key)
        files.append(item["file"])
        if len(files) >= k:
            break
    return files


def search_fts(ret: Retriever, q: str, k: int = 5) -> List[str]:
    terms = list(dict.fromkeys(w.lower() for w in re.findall(r"[A-Za-z0-9]+", q) if len(w) > 1 and w.lower() not in STOP))[:12]
    if not terms:
        return []
    fts = " OR ".join('"' + w + '"' for w in terms)
    conn = sqlite3.connect(ret.root / "knowledge_base.sqlite3")
    try:
        hits = conn.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 60", (fts,)).fetchall()
    finally:
        conn.close()
    files: List[str] = []
    seen_pages = set()
    for (i,) in hits:
        item = ret.rows[int(i)]
        key = (item["file"], item["page"])
        if key in seen_pages:
            continue
        seen_pages.add(key)
        files.append(item["file"])
        if len(files) >= k:
            break
    return files


def search_hybrid(ret: Retriever, q: str, k: int = 5) -> List[str]:
    return [r["file"] for r in ret.search(q, k)]


def score_mode(fn, ret: Retriever, k: int = 5) -> Dict[str, object]:
    hit_at_5 = 0
    mrr_sum = 0.0
    p_sum = 0.0
    details = []
    for q, expected in BENCHMARK:
        got = fn(ret, q, k)
        relevant_ranks = [idx for idx, f in enumerate(got, 1) if f in expected]
        hit = 1 if relevant_ranks else 0
        rr = (1.0 / relevant_ranks[0]) if relevant_ranks else 0.0
        prec = len(relevant_ranks) / k
        hit_at_5 += hit
        mrr_sum += rr
        p_sum += prec
        details.append({"question": q, "expected": sorted(expected), "top_k_files": got, "hit": bool(hit), "rr": round(rr, 4)})
    n = len(BENCHMARK)
    return {
        "k": k,
        "num_queries": n,
        "doc_hit_rate_at_5": round(hit_at_5 / n, 4),
        "mrr_at_5": round(mrr_sum / n, 4),
        "precision_at_5": round(p_sum / n, 4),
        "details": details,
    }


def main() -> None:
    print("Loading offline GeoRAG Retriever (FAISS + ONNX MiniLM + FTS5)...")
    ret = Retriever()
    report = {
        "corpus_chunks": len(ret.rows),
        "benchmark_queries": len(BENCHMARK),
        "note": "Document-level retrieval benchmark (checks whether expected official AP/GoI PDFs appear in top-5 distinct pages).",
        "modes": {
            "dense_faiss_only": score_mode(search_dense, ret, 5),
            "keyword_fts5_only": score_mode(search_fts, ret, 5),
            "hybrid_faiss_fts5_diversified": score_mode(search_hybrid, ret, 5),
        },
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Strip verbose details only in printed summary; keep full report in JSON
    OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for name, m in report["modes"].items():
        print(f"  {name:32s} | Hit@5={m['doc_hit_rate_at_5']*100:5.1f}% | MRR@5={m['mrr_at_5']:.4f} | P@5={m['precision_at_5']:.4f}")
    print(f"Saved -> {OUT_PATH}")


if __name__ == "__main__":
    main()
