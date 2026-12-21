"""Pluggable LLM synthesis + automated citation/grounding verification for GeoRAG-X.

Provider priority (reads environment variables only; never stores or logs keys):
  1. Gemini API  (GEMINI_API_KEY, optional GEMINI_MODEL)
  2. OpenAI API  (OPENAI_API_KEY, optional OPENAI_MODEL)
  3. Local Ollama (OLLAMA_URL, optional OLLAMA_MODEL)
  4. Extractive grounded fallback (strictly summarizes retrieved evidence &
     spatial measurements with inline [k] citations when no LLM is configured).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

import httpx

CITATION_BLOCK_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
PORTAL_ENV_PATH = Path(__file__).resolve().parent / ".env"


def _load_portal_env() -> None:
    """Load portal/.env into process environment without overriding shell env vars."""
    if not PORTAL_ENV_PATH.exists():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(dotenv_path=PORTAL_ENV_PATH, override=False)
    except Exception:
        # Minimal fallback parser if python-dotenv is unavailable
        for raw in PORTAL_ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


def build_grounded_prompt(
    question: str,
    ml_model: Dict[str, Any],
    gis_factors: Dict[str, Any],
    screening_flags: Dict[str, Any],
    evidence: List[Dict[str, Any]],
) -> str:
    ev_lines = []
    for i, ev in enumerate(evidence, 1):
        ev_lines.append(
            f"[{i}] {ev['title']} | PDF p.{ev['page']} | {ev.get('date', '')} | "
            f"extraction={ev.get('extraction', 'unknown')} | {ev.get('url', '')}\n{ev['text']}"
        )
    return (
        "You are GeoRAG-X, an academic urban land-use decision-support assistant for Vijayawada.\n"
        "RULES:\n"
        "- Use ONLY the supplied ML predictions, GIS measurements, screening flags, and retrieved PDF evidence.\n"
        f"- Cite regulatory statements inline using separate brackets like [1] [2], using ONLY numbers 1 to {len(evidence)}.\n"
        "- Never invent rules, setback numbers, or zoning approvals.\n"
        "- Clearly note if any cited page uses OCR (ocr_unverified).\n"
        "- State which authoritative records (e.g., certified FTL, notified APCRDA Master Plan/ZDP, cadastral survey) are needed.\n\n"
        f"Question: {question}\n\n"
        f"ML Trajectory ({ml_model['name']}): {json.dumps(ml_model['predictions'])} | "
        f"Transition 2015->2025: {ml_model['transition_2015_2025']} | Benchmark OA: {ml_model['benchmark_oa']}\n"
        f"GIS Factors (30 m): {json.dumps(gis_factors)}\n"
        f"Screening Flags (proxy only): {json.dumps(screening_flags)}\n\n"
        "Retrieved Regulatory Evidence:\n" + "\n\n".join(ev_lines)
    )


def verify_grounding(answer_text: str, evidence: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Check every inline [k] citation against retrieved evidence chunks."""
    n = len(evidence)
    raw_nums: List[int] = []
    for block in CITATION_BLOCK_RE.findall(answer_text or ""):
        for part in block.split(","):
            raw_nums.append(int(part.strip()))
    unique_nums = sorted(set(raw_nums))
    valid = [k for k in unique_nums if 1 <= k <= n]
    invalid = [k for k in unique_nums if k < 1 or k > n]
    ocr_cited = [
        k for k in valid
        if str(evidence[k - 1].get("extraction", "")).lower().startswith("ocr")
    ]
    score = (len(valid) / len(unique_nums)) if unique_nums else (1.0 if n == 0 else 0.0)
    return {
        "citations_found": unique_nums,
        "valid_citations": valid,
        "invalid_citations": invalid,
        "ocr_cited_indices": ocr_cited,
        "grounding_score": round(score, 4),
        "all_citations_valid": len(invalid) == 0 and (len(valid) > 0 or n == 0),
        "ocr_warning": (
            f"Cited chunk(s) {ocr_cited} came from OCR on scanned PDFs — verify exact numbers in the original PDF."
            if ocr_cited else None
        ),
    }


def _required_records(flags: Dict[str, Any]) -> List[str]:
    reqs = [
        "Notified APCRDA / VMC Master Plan & Zonal Development Plan parcel zoning",
        "Revenue / cadastral survey boundary and latest AP Government Orders",
    ]
    f = flags.get("flags", {})
    if f.get("mapped_water") or f.get("water_proximity_review_100m"):
        reqs.append("Certified Full Tank Level (FTL) / river-bank & notified wetland boundary (Irrigation / MoEFCC)")
    if f.get("steep_slope_review_15deg"):
        reqs.append("Site-specific topographic / geotechnical hill-slope clearance")
    if f.get("remote_road_review_500m"):
        reqs.append("Verified public access road width & Right-of-Way (ROW) certificate")
    return reqs


def _extractive_synthesis(
    ml_model: Dict[str, Any],
    gis_factors: Dict[str, Any],
    screening_flags: Dict[str, Any],
    evidence: List[Dict[str, Any]],
) -> str:
    preds = ml_model["predictions"]
    lines = [
        f"Land-use observation (model prediction, OA {ml_model['benchmark_oa']*100:.2f}%): "
        f"2015 = {preds['2015']['class_name']}, 2020 = {preds['2020']['class_name']}, "
        f"2025 = {preds['2025']['class_name']} ({ml_model['transition_2015_2025']}).",
    ]
    parts = []
    if gis_factors.get("elevation_m") is not None:
        parts.append(f"elevation {gis_factors['elevation_m']} m")
    if gis_factors.get("slope_deg") is not None:
        parts.append(f"slope {gis_factors['slope_deg']}°")
    if gis_factors.get("distance_rivers_m_osm2026") is not None:
        parts.append(f"river distance {gis_factors['distance_rivers_m_osm2026']} m")
    if gis_factors.get("distance_roads_m_osm2026") is not None:
        parts.append(f"road distance {gis_factors['distance_roads_m_osm2026']} m")
    if parts:
        lines.append("Spatial context (30 m GIS): " + ", ".join(parts) + ".")

    active_flags = [k for k, v in screening_flags.get("flags", {}).items() if v is True]
    lines.append(
        "Prototype screening flags active: " + (", ".join(active_flags) if active_flags else "none") +
        " (review triggers only, NOT legal setbacks)."
    )

    if evidence:
        lines.append("Relevant regulatory evidence retrieved:")
        for i, ev in enumerate(evidence[:3], 1):
            snippet = " ".join(ev["text"].split())[:220]
            lines.append(f"- [{i}] {ev['title']} (p.{ev['page']}): \"{snippet}...\"")

    reqs = _required_records(screening_flags)
    lines.append("Authoritative records needed before any decision: " + "; ".join(reqs) + ".")
    return "\n".join(lines)


def synthesize_assessment(
    question: str,
    ml_model: Dict[str, Any],
    gis_factors: Dict[str, Any],
    screening_flags: Dict[str, Any],
    evidence: List[Dict[str, Any]],
) -> Dict[str, Any]:
    _load_portal_env()
    prompt = build_grounded_prompt(question, ml_model, gis_factors, screening_flags, evidence)
    provider = "extractive_fallback"
    model_name = "deterministic-extractive-v1"
    answer_text = ""
    error_note = None

    gemini_key = os.getenv("GEMINI_API_KEY")
    openai_key = os.getenv("OPENAI_API_KEY")
    ollama_url = os.getenv("OLLAMA_URL")

    try:
        if gemini_key:
            model_name = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            resp = httpx.post(
                url,
                params={"key": gemini_key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=30.0,
            )
            resp.raise_for_status()
            data = resp.json()
            answer_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            provider = "gemini"
        elif openai_key:
            model_name = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {openai_key}"},
                json={
                    "model": model_name,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.1,
                },
                timeout=30.0,
            )
            resp.raise_for_status()
            answer_text = resp.json()["choices"][0]["message"]["content"].strip()
            provider = "openai"
        elif ollama_url:
            model_name = os.getenv("OLLAMA_MODEL", "llama3.1")
            resp = httpx.post(
                ollama_url.rstrip("/") + "/api/generate",
                json={"model": model_name, "prompt": prompt, "stream": False},
                timeout=60.0,
            )
            resp.raise_for_status()
            answer_text = resp.json().get("response", "").strip()
            provider = "ollama"
    except Exception as exc:
        error_note = f"{type(exc).__name__}: {exc}"

    if not answer_text:
        provider = "extractive_fallback"
        model_name = "deterministic-extractive-v1"
        answer_text = _extractive_synthesis(ml_model, gis_factors, screening_flags, evidence)

    grounding = verify_grounding(answer_text, evidence)
    return {
        "provider": provider,
        "model": model_name,
        "answer": answer_text,
        "grounding": grounding,
        "required_records": _required_records(screening_flags),
        "provider_note": (
            "Synthesized deterministically from retrieved evidence (set GEMINI_API_KEY, OPENAI_API_KEY, or OLLAMA_URL for LLM prose)."
            if provider == "extractive_fallback" else None
        ),
        "llm_error": error_note,
    }
