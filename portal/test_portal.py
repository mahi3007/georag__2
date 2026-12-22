"""End-to-end verification tests for the GeoRAG-X WMS & Assessment Portal."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from server import app  # noqa: E402

client = TestClient(app)


def run() -> None:
    print("1. Testing /wms GetCapabilities (1.3.0 & 1.1.1)...")
    for ver in ("1.3.0", "1.1.1"):
        r = client.get(f"/wms?SERVICE=WMS&VERSION={ver}&REQUEST=GetCapabilities")
        assert r.status_code == 200, f"GetCapabilities {ver} failed: {r.status_code}"
        root = ET.fromstring(r.content)
        names = [e.text for e in root.iter() if e.tag.endswith("Name") and e.text and e.text.startswith("georag:")]
        assert len(names) >= 31, f"Expected >=31 georag layers, got {len(names)}"
        print(f"   OK v{ver}: {len(names)} layers")

    print("2. Testing /wms GetMap (EPSG:3857 & EPSG:4326 transparent PNG)...")
    r3857 = client.get(
        "/wms?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS=georag:lulc_2025&STYLES="
        "&SRS=EPSG:3857&BBOX=8966784,1853294,8987935,1874142&WIDTH=256&HEIGHT=256&FORMAT=image/png&TRANSPARENT=TRUE"
    )
    assert r3857.status_code == 200 and r3857.headers["content-type"] == "image/png"
    im = Image.open(BytesIO(r3857.content))
    assert im.size == (256, 256) and im.mode == "RGBA"
    colors = set(im.getdata())
    assert len(colors) >= 4, f"Expected multiple LULC colors, got {colors}"
    # Verify exact Track B colors exist (Built-up #d62728, Vegetation #2ca02c, Water #1f77b4)
    rgb_set = {(c[0], c[1], c[2]) for c in colors if c[3] == 255}
    for name, expected in [("Built-up", (0xD6, 0x27, 0x28)), ("Vegetation", (0x2C, 0xA0, 0x2C)), ("Water", (0x1F, 0x77, 0xB4))]:
        assert expected in rgb_set, f"Missing expected color {name} {expected} in {rgb_set}"
    print(f"   OK EPSG:3857: 256x256 RGBA, unique RGBA={len(colors)}, Track B colors verified!")

    r4326 = client.get(
        "/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=georag:urban_expansion_2015_2025&STYLES="
        "&CRS=EPSG:4326&BBOX=16.416,80.555,16.596,80.742&WIDTH=256&HEIGHT=256&FORMAT=image/png&TRANSPARENT=TRUE"
    )
    assert r4326.status_code == 200 and r4326.headers["content-type"] == "image/png"
    im2 = Image.open(BytesIO(r4326.content))
    transp = sum(1 for p in im2.getdata() if p[3] == 0)
    assert transp > 0, "Expected transparent NoData pixels in urban_expansion_2015_2025"
    print(f"   OK EPSG:4326 (1.3.0 lat,lon): transparent px={transp}/{256*256}")

    for new_lyr in ("georag:road_distance_2020", "georag:road_distance_2025", "georag:water_distance_2020", "georag:water_distance_2025"):
        rn = client.get(f"/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS={new_lyr}&STYLES=&CRS=EPSG:4326&BBOX=16.416,80.555,16.596,80.742&WIDTH=256&HEIGHT=256&FORMAT=image/png&TRANSPARENT=TRUE")
        assert rn.status_code == 200 and rn.headers["content-type"] == "image/png", f"GetMap failed for {new_lyr}"
    print("   OK All 4 new OSM 2020/2025 distance WMS layers rendered!")
    print("3. Testing /wms GetLegendGraphic...")
    rl = client.get("/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetLegendGraphic&LAYER=georag:lulc_2025&FORMAT=image/png")
    assert rl.status_code == 200 and rl.headers["content-type"] == "image/png"
    iml = Image.open(BytesIO(rl.content))
    print(f"   OK Legend: {iml.size}")

    print("4. Testing /wms GetFeatureInfo (valid & outside pixel)...")
    ri = client.get(
        "/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetFeatureInfo&QUERY_LAYERS=georag:lulc_2025&LAYERS=georag:lulc_2025"
        "&CRS=EPSG:4326&BBOX=16.416,80.555,16.596,80.742&WIDTH=256&HEIGHT=256&I=128&J=128&INFO_FORMAT=application/json"
    )
    assert ri.status_code == 200
    print("   OK Center FeatureInfo:", json.dumps(ri.json()))

    ro = client.get(
        "/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetFeatureInfo&QUERY_LAYERS=georag:lulc_2025&LAYERS=georag:lulc_2025"
        "&CRS=EPSG:4326&BBOX=10.0,70.0,11.0,71.0&WIDTH=256&HEIGHT=256&I=128&J=128&INFO_FORMAT=application/json"
    )
    assert ro.status_code == 200 and ro.json()["value"] is None
    print("   OK Outside AOI FeatureInfo: value=None as expected")

    print("5. Testing /api/catalog & /api/stats...")
    rc = client.get("/api/catalog")
    assert rc.status_code == 200
    cat = rc.json()
    assert len(cat["groups"]) == 8
    print(f"   OK Catalog: {len(cat['groups'])} groups, {len(cat['layers'])} layers")

    rs = client.get("/api/stats")
    stats_body = rs.json()
    assert rs.status_code == 200 and len(stats_body["comparison"]) >= 3
    tc = stats_body["transformer_comparison"]
    assert tc is not None and len(tc["rows"]) == 8
    assert tc["rows"][0]["model"] == "Temporal residual hybrid"
    ue = stats_body["uncertainty_evaluation"]
    assert ue is not None and ue["rows"] == 298340
    ce = stats_body["change_evaluation"]
    assert ce is not None and set(ce["periods"].keys()) == {"2015-2020", "2020-2025", "2015-2025"}
    print("   OK Stats:", stats_body["derived_validation"], "| transformer rows:", len(tc["rows"]), "| uncertainty rows:", ue["rows"])

    print("6. Testing /api/assess (ML + GIS + Screening + Offline RAG)...")
    ra = client.get("/api/assess?lat=16.51800&lon=80.72832&top_k=5")
    assert ra.status_code == 200
    data = ra.json()
    assert data["in_study_area"] is True
    assert data["ml_model"]["predictions"]["2015"]["class_name"] == "Vegetation"
    assert data["ml_model"]["predictions"]["2025"]["class_name"] == "Built-up"
    assert data["gis_factors"]["elevation_m"] is not None
    assert data["gis_factors"]["distance_roads_2020_m"] is not None
    assert data["gis_factors"]["distance_roads_2025_m"] is not None
    assert data["gis_factors"]["distance_water_2020_m"] is not None
    assert data["gis_factors"]["distance_water_2025_m"] is not None
    assert data["factor_deltas"]["road_distance_2020_to_2025_m"] is not None
    assert data["factor_deltas"]["water_distance_2020_to_2025_m"] is not None
    assert data["rag"]["status"] == "ok", f"RAG failed: {data['rag']['status']}"
    assert len(data["rag"]["evidence"]) == 5
    syn = data["rag"]["synthesis"]
    assert syn["answer"], "Empty synthesis answer"
    assert syn["grounding"]["invalid_citations"] == [], f"Invalid citations: {syn['grounding']} | provider={syn['provider']}"
    assert len(syn["required_records"]) >= 2
    print("   OK Assess (Veg->Built-up):", data["ml_model"]["transition_2015_2025"], "| elev:", data["gis_factors"]["elevation_m"], "| road_Δ:", data["factor_deltas"]["road_distance_2020_to_2025_m"], "| RAG hits:", len(data["rag"]["evidence"]), "| Grounding:", syn["grounding"]["grounding_score"], f"({syn['provider']})")
    ra2 = client.get("/api/assess?lat=16.51746&lon=80.56689&top_k=2")
    assert ra2.status_code == 200 and ra2.json()["rag"]["status"] == "ok"
    assert ra2.json()["ml_model"]["predictions"]["2025"]["class_name"] == "Water"
    print("   OK Assess (Water):", ra2.json()["ml_model"]["predictions"]["2025"]["class_name"], "| water flag:", ra2.json()["screening_flags"]["flags"]["mapped_water"])

    print("7. Testing security, validation & rag_eval...")
    assert client.get("/favicon.ico").status_code == 204
    assert client.get("/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=georag:lulc_2025&BBOX=10,10,5,5&CRS=EPSG:4326").status_code == 400
    assert client.get("/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=georag:lulc_2025&BBOX=16.4,80.5,16.6,80.7&CRS=EPSG:4326&WIDTH=abc").status_code == 400
    assert client.get("/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetFeatureInfo&QUERY_LAYERS=georag:lulc_2025&BBOX=16.4,80.5,16.6,80.7&CRS=EPSG:4326&WIDTH=100&HEIGHT=100&I=500&J=50").status_code == 400
    assert client.get("/api/proxy/wms?target=http://127.0.0.1:8000/api/stats").status_code == 403
    assert client.get("/api/proxy/wms?target=https://example.com/wms").status_code == 403
    re_modes = client.get("/api/stats").json()["rag_eval"]["modes"]
    assert "hybrid_faiss_fts5_diversified" in re_modes
    print("   OK Security/validation + rag_eval MRR@5:", re_modes["hybrid_faiss_fts5_diversified"]["mrr_at_5"])

    print("8. Testing live proxied Bhuvan WMS...")
    for label, target, layer in [
        ("Krishna LULC 10K", "https://bhuvan-vec1.nrsc.gov.in/bhuvan/wms", "sisdpv2:AP_Krishna_lulc_v2"),
        ("LULC 250K 2024-25", "https://bhuvan-ras2.nrsc.gov.in/cgi-bin/LULC250K.exe", "LULC250K_2425"),
        ("Vijayawada Urban Guide", "https://bhuvan-vec1.nrsc.gov.in/bhuvan/wms", "tour:AP_VI_LUG"),
    ]:
        rp = client.get(
            "/api/proxy/wms",
            params={
                "target": target, "SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetMap",
                "LAYERS": layer, "STYLES": "", "SRS": "EPSG:4326",
                "BBOX": "80.55,16.42,80.74,16.60", "WIDTH": "256", "HEIGHT": "256",
                "FORMAT": "image/png", "TRANSPARENT": "TRUE",
            },
        )
        assert rp.status_code == 200 and "image" in rp.headers.get("content-type", ""), f"Proxy failed for {label}: {rp.status_code}"
        print(f"   OK Proxy {label}: {len(rp.content)} B ({rp.headers.get('content-type')})")

    print("9. Testing / (index.html)...")
    rh = client.get("/")
    assert rh.status_code == 200 and "GeoRAG-X" in rh.text and "btn-swipe" in rh.text
    print("   OK index.html served")
    print("\nALL PORTAL TESTS PASSED!")


if __name__ == "__main__":
    run()
