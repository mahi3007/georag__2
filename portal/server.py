"""GeoRAG-X Vijayawada Web Portal — FastAPI WMS 1.3.0/1.1.1 + GeoRAG API Server.

Serves:
  - /                       Interactive Leaflet GeoRAG-X Web Portal
  - /wms                    Standard OGC WMS 1.1.1 / 1.3.0 (GetCapabilities, GetMap,
                            GetFeatureInfo, GetLegendGraphic)
  - /api/catalog            Full 8-group layer catalog (local + verified external + planned)
  - /api/assess             Location-specific GeoRAG-X assessment (ML + GIS + Flags + RAG)
  - /api/stats              Real benchmark & temporal change CSV statistics
  - /api/proxy/wms          Allowlisted CORS proxy for verified external WMS servers
"""
from __future__ import annotations

import asyncio
import csv
import json
import sys
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urlparse

import httpx
import numpy as np
import rasterio
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageFont
from pyproj import Transformer
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject, transform_bounds

from llm_engine import synthesize_assessment
from wms_catalog import (
    ALL_PROXY_HOSTS,
    FACTOR_LULC_COLORS,
    LOCAL_LAYERS,
    STUDY_BBOX_4326,
    TRACK_B_COLORS,
    build_public_catalog,
)

PORTAL_DIR = Path(__file__).resolve().parent
ROOT = PORTAL_DIR.parent
STATIC_DIR = PORTAL_DIR / "static"
ML_DIR = PORTAL_DIR / "data" / "ml" / "temporal_residual_hybrid"
RAG_SCRIPTS = ROOT / "GeoRAG_Vijayawada" / "scripts"
GIS_DIR = ROOT / "GeoRAG_Vijayawada" / "gis"
FACTOR_DIR = ROOT / "Factor_Maps"
HANDOFF_DIR = ROOT / "GeoRAG_X_Teammate_Handoff"
BENCHMARKS_DIR = PORTAL_DIR / "benchmarks"

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    for name in ("georag:lulc_2015", "georag:lulc_2020", "georag:lulc_2025", "georag:urban_expansion_2015_2025"):
        info = LOCAL_LAYERS.get(name)
        if info and Path(info["path"]).exists():
            try:
                _load_raster_cached(info["path"])
            except Exception:
                pass
    try:
        yield
    finally:
        for loop_id, client in list(_PROXY_CLIENTS.items()):
            _PROXY_CLIENTS.pop(loop_id, None)
            if not client.is_closed:
                try:
                    await client.aclose()
                except Exception:
                    pass


app = FastAPI(
    title="GeoRAG-X Vijayawada WMS & Assessment Portal",
    version="1.1.0",
    lifespan=_lifespan,
)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Performance caches: in-memory rasters, rendered PNG tiles, legends, proxy
# ---------------------------------------------------------------------------
_RASTER_CACHE: Dict[str, Dict[str, Any]] = {}
_RASTER_LOCK = threading.Lock()

_TILE_CACHE: "OrderedDict[Tuple[Any, ...], bytes]" = OrderedDict()
_TILE_LOCK = threading.Lock()
_MAX_TILE_CACHE = 1024

_EMPTY_PNG_CACHE: Dict[Tuple[int, int, bool], bytes] = {}
_LEGEND_CACHE: Dict[str, bytes] = {}

_PROXY_CACHE: "OrderedDict[str, Tuple[float, bytes, str, int]]" = OrderedDict()
_PROXY_TTL_SEC = 3600.0
_MAX_PROXY_CACHE = 512
_PROXY_INFLIGHT: Dict[Tuple[int, str], asyncio.Lock] = {}
_PROXY_CLIENTS: Dict[int, httpx.AsyncClient] = {}


def _get_empty_png(width: int, height: int, transparent: bool) -> bytes:
    key = (width, height, transparent)
    cached = _EMPTY_PNG_CACHE.get(key)
    if cached is not None:
        return cached
    color = (0, 0, 0, 0) if transparent else (255, 255, 255, 255)
    buf = BytesIO()
    Image.new("RGBA", (width, height), color).save(buf, format="PNG", compress_level=1)
    data = buf.getvalue()
    if len(_EMPTY_PNG_CACHE) < 32:
        _EMPTY_PNG_CACHE[key] = data
    return data


def _load_raster_cached(path_str: str) -> Dict[str, Any]:
    """Keep local GeoTIFF pixels & CRS bounds in RAM for instant warping."""
    entry = _RASTER_CACHE.get(path_str)
    if entry is not None:
        return entry
    with _RASTER_LOCK:
        entry = _RASTER_CACHE.get(path_str)
        if entry is not None:
            return entry
        with rasterio.open(path_str) as src:
            arr = src.read(1)
            crs_str = src.crs.to_string() if src.crs else "EPSG:4326"
            b = src.bounds
            bounds_by_crs: Dict[str, Tuple[float, float, float, float]] = {
                crs_str.upper(): (float(b.left), float(b.bottom), float(b.right), float(b.top)),
            }
            for target_crs in ("EPSG:4326", "EPSG:3857"):
                if target_crs not in bounds_by_crs and src.crs:
                    tb = transform_bounds(src.crs, target_crs, b.left, b.bottom, b.right, b.top, densify_pts=8)
                    bounds_by_crs[target_crs] = tuple(float(v) for v in tb)
            entry = {
                "array": arr,
                "dtype": str(src.dtypes[0]),
                "transform": src.transform,
                "crs": src.crs,
                "crs_str": crs_str,
                "nodata": src.nodata,
                "bounds_by_crs": bounds_by_crs,
                "height": int(src.height),
                "width": int(src.width),
            }
        _RASTER_CACHE[path_str] = entry
        return entry


def _get_proxy_client() -> httpx.AsyncClient:
    loop_id = id(asyncio.get_running_loop())
    client = _PROXY_CLIENTS.get(loop_id)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=8.0),
            follow_redirects=False,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=60.0),
            headers={"User-Agent": "GeoRAG-X-Portal/1.1"},
        )
        _PROXY_CLIENTS[loop_id] = client
    return client


# Lazy-loaded offline RAG retriever (thread-safe; uses bundled ONNX MiniLM + FAISS + FTS5)
_RETRIEVER = None
_RETRIEVER_ERR: Optional[str] = None
_RETRIEVER_LOCK = threading.Lock()


def get_retriever():
    global _RETRIEVER, _RETRIEVER_ERR
    if _RETRIEVER is not None:
        return _RETRIEVER
    with _RETRIEVER_LOCK:
        if _RETRIEVER is not None:
            return _RETRIEVER
        if _RETRIEVER_ERR is not None:
            return None
        try:
            if str(RAG_SCRIPTS) not in sys.path:
                sys.path.insert(0, str(RAG_SCRIPTS))
            from rag_core import Retriever  # type: ignore

            _RETRIEVER = Retriever()
            return _RETRIEVER
        except Exception as exc:
            _RETRIEVER_ERR = f"{type(exc).__name__}: {exc}"
            return None


def _hex_to_rgba(hx: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    h = hx.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def _colorize_array(arr: np.ndarray, nodata: Optional[float], style_def: Dict[str, Any]) -> np.ndarray:
    """Convert a 2D raster array into an RGBA uint8 image matching the layer's legend."""
    h, w = arr.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)

    if nodata is None:
        valid = np.isfinite(arr)
    else:
        valid = np.isfinite(arr) & (arr != nodata)

    mode = style_def["mode"]
    if mode == "categorical":
        cmap: Dict[int, Tuple[str, str]] = style_def["colors"]
        for val, (hx, _lbl) in cmap.items():
            mask = valid & (arr == val)
            if mask.any():
                rgba[mask] = _hex_to_rgba(hx, 255)
    elif mode == "bitmask":
        # screening_flags.tif: 0 = no flag (light green tint), >0 colored by severity
        arr_i = np.where(valid, arr, 0).astype(np.int64)
        rgba[valid & (arr_i == 0)] = (34, 197, 94, 40)
        for mask_cond, hx in [
            (arr_i == 8, "#facc15"),
            (arr_i == 4, "#fb923c"),
            (arr_i == 2, "#38bdf8"),
            ((arr_i & 1) == 1, "#2563eb"),
            (arr_i >= 10, "#ef4444"),
            ((arr_i > 0) & (arr_i != 8) & (arr_i != 4) & (arr_i != 2) & ((arr_i & 1) == 0) & (arr_i < 10), "#f97316"),
        ]:
            m = valid & mask_cond
            if m.any():
                rgba[m] = _hex_to_rgba(hx, 220)
    elif mode == "ramp":
        stops: List[Tuple[float, str, str]] = style_def["stops"]
        xs = np.array([s[0] for s in stops], dtype=np.float32)
        cs = np.array([_hex_to_rgba(s[1], 255) for s in stops], dtype=np.float32)
        vals = np.clip(arr[valid].astype(np.float32), xs[0], xs[-1])
        out = np.empty((vals.size, 4), dtype=np.uint8)
        for ch in range(4):
            out[:, ch] = np.interp(vals, xs, cs[:, ch]).astype(np.uint8)
        rgba[valid] = out
    return rgba


def _parse_bbox(bbox_str: str, crs: str, version: str) -> Tuple[float, float, float, float]:
    if not bbox_str:
        raise HTTPException(400, "Missing BBOX parameter")
    try:
        parts = [float(p) for p in bbox_str.split(",")]
    except ValueError:
        raise HTTPException(400, f"Invalid numeric BBOX: {bbox_str}")
    if len(parts) != 4:
        raise HTTPException(400, f"Invalid BBOX: {bbox_str}")
    # WMS 1.3.0 with EPSG:4326 uses (lat_min, lon_min, lat_max, lon_max) axis order
    if version.startswith("1.3") and crs.upper() in ("EPSG:4326",):
        xmin, ymin, xmax, ymax = parts[1], parts[0], parts[3], parts[2]
    else:
        xmin, ymin, xmax, ymax = parts[0], parts[1], parts[2], parts[3]
    if not (np.isfinite([xmin, ymin, xmax, ymax]).all() and xmax > xmin and ymax > ymin):
        raise HTTPException(400, f"Degenerate or non-finite BBOX: {bbox_str}")
    return xmin, ymin, xmax, ymax


def _wms_capabilities(base_url: str, version: str = "1.3.0") -> str:
    tag = "WMS_Capabilities" if version.startswith("1.3") else "WMT_MS_Capabilities"
    ns = ' xmlns="http://www.opengis.net/wms" xmlns:xlink="http://www.w3.org/1999/xlink"' if version.startswith("1.3") else ""
    crs_tag = "CRS" if version.startswith("1.3") else "SRS"

    layer_xmls: List[str] = []
    for name, info in LOCAL_LAYERS.items():
        if not Path(info["path"]).exists():
            continue
        w, s, e, n = info["bbox_4326"]
        title = _xml_esc(info["title"])
        abstract = _xml_esc(info["abstract"])
        legend_url = _xml_esc(f"{base_url}?SERVICE=WMS&VERSION={version}&REQUEST=GetLegendGraphic&LAYER={name}&FORMAT=image/png")
        if version.startswith("1.3"):
            geo_box = (
                f"<EX_GeographicBoundingBox>"
                f"<westBoundLongitude>{w}</westBoundLongitude><eastBoundLongitude>{e}</eastBoundLongitude>"
                f"<southBoundLatitude>{s}</southBoundLatitude><northBoundLatitude>{n}</northBoundLatitude>"
                f"</EX_GeographicBoundingBox>"
            )
            bb_4326 = f'<BoundingBox CRS="EPSG:4326" minx="{s}" miny="{w}" maxx="{n}" maxy="{e}"/>'
        else:
            geo_box = f'<LatLonBoundingBox minx="{w}" miny="{s}" maxx="{e}" maxy="{n}"/>'
            bb_4326 = f'<BoundingBox SRS="EPSG:4326" minx="{w}" miny="{s}" maxx="{e}" maxy="{n}"/>'
        layer_xmls.append(
            f"""
      <Layer queryable="1" opaque="0">
        <Name>{_xml_esc(name)}</Name>
        <Title>{title}</Title>
        <Abstract>{abstract}</Abstract>
        <{crs_tag}>EPSG:4326</{crs_tag}>
        <{crs_tag}>EPSG:3857</{crs_tag}>
        <{crs_tag}>EPSG:32644</{crs_tag}>
        {geo_box}
        {bb_4326}
        <Style>
          <Name>default</Name>
          <Title>Default GeoRAG-X Style</Title>
          <LegendURL width="220" height="120">
            <Format>image/png</Format>
            <OnlineResource xmlns:xlink="http://www.w3.org/1999/xlink" xlink:type="simple" xlink:href="{legend_url}"/>
          </LegendURL>
        </Style>
      </Layer>"""
        )

    sw, ss, se, sn = STUDY_BBOX_4326
    if version.startswith("1.3"):
        root_geo = (
            f"<EX_GeographicBoundingBox>"
            f"<westBoundLongitude>{sw}</westBoundLongitude><eastBoundLongitude>{se}</eastBoundLongitude>"
            f"<southBoundLatitude>{ss}</southBoundLatitude><northBoundLatitude>{sn}</northBoundLatitude>"
            f"</EX_GeographicBoundingBox>"
        )
    else:
        root_geo = f'<LatLonBoundingBox minx="{sw}" miny="{ss}" maxx="{se}" maxy="{sn}"/>'

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<{tag} version="{version}"{ns}>
  <Service>
    <Name>WMS</Name>
    <Title>GeoRAG-X Vijayawada Local WMS</Title>
    <Abstract>Evidence-grounded LULC predictions, spatiotemporal change maps, GIS spatial factors, and prototype constraint screening layers for Vijayawada, Andhra Pradesh (2015/2020/2025). Outputs are academic prototype layers, not verified legal zoning.</Abstract>
    <OnlineResource xmlns:xlink="http://www.w3.org/1999/xlink" xlink:type="simple" xlink:href="{_xml_esc(base_url)}"/>
  </Service>
  <Capability>
    <Request>
      <GetCapabilities>
        <Format>text/xml</Format>
        <DCPType><HTTP><Get><OnlineResource xmlns:xlink="http://www.w3.org/1999/xlink" xlink:type="simple" xlink:href="{_xml_esc(base_url)}?"/></Get></HTTP></DCPType>
      </GetCapabilities>
      <GetMap>
        <Format>image/png</Format>
        <DCPType><HTTP><Get><OnlineResource xmlns:xlink="http://www.w3.org/1999/xlink" xlink:type="simple" xlink:href="{_xml_esc(base_url)}?"/></Get></HTTP></DCPType>
      </GetMap>
      <GetFeatureInfo>
        <Format>application/json</Format>
        <Format>text/plain</Format>
        <DCPType><HTTP><Get><OnlineResource xmlns:xlink="http://www.w3.org/1999/xlink" xlink:type="simple" xlink:href="{_xml_esc(base_url)}?"/></Get></HTTP></DCPType>
      </GetFeatureInfo>
    </Request>
    <Exception><Format>XML</Format></Exception>
    <Layer>
      <Title>GeoRAG-X Vijayawada Layers</Title>
      <{crs_tag}>EPSG:4326</{crs_tag}>
      <{crs_tag}>EPSG:3857</{crs_tag}>
      <{crs_tag}>EPSG:32644</{crs_tag}>
      {root_geo}
      {"".join(layer_xmls)}
    </Layer>
  </Capability>
</{tag}>"""


def _xml_esc(s: str) -> str:
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _render_legend_png(layer_name: str) -> bytes:
    info = LOCAL_LAYERS.get(layer_name)
    if not info:
        raise HTTPException(404, f"Unknown layer: {layer_name}")
    style = info["style"]
    mode = style["mode"]

    items: List[Tuple[str, str]] = []
    if mode == "categorical":
        for _k, (hx, lbl) in sorted(style["colors"].items()):
            items.append((hx, lbl))
    elif mode == "bitmask":
        items = [
            ("#2563eb", "Mapped Water (bit 1)"),
            ("#38bdf8", "Within 100 m Water (bit 2)"),
            ("#fb923c", "Slope >= 15 deg (bit 4)"),
            ("#facc15", "Road Dist > 500 m (bit 8)"),
            ("#ef4444", "Multiple Flags Active"),
        ]
    elif mode == "ramp":
        stops = style["stops"]
        w, h = 220, 54
        img = Image.new("RGBA", (w, h), (251, 250, 247, 255))
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default()
        draw.text((6, 4), info.get("unit", "Value"), fill=(74, 78, 71, 255), font=font)
        bar_x0, bar_x1, bar_y0, bar_y1 = 6, w - 6, 19, 32
        xs = np.array([s[0] for s in stops], dtype=np.float32)
        cs = np.array([_hex_to_rgba(s[1], 255) for s in stops], dtype=np.float32)
        for px in range(bar_x0, bar_x1 + 1):
            frac = (px - bar_x0) / max(bar_x1 - bar_x0, 1)
            val = xs[0] + frac * (xs[-1] - xs[0])
            rgba_px = (
                int(np.interp(val, xs, cs[:, 0])),
                int(np.interp(val, xs, cs[:, 1])),
                int(np.interp(val, xs, cs[:, 2])),
                255,
            )
            draw.line([(px, bar_y0), (px, bar_y1)], fill=rgba_px)
        draw.rectangle([bar_x0, bar_y0, bar_x1, bar_y1], outline=(26, 28, 25, 48))
        draw.text((bar_x0, 37), str(stops[0][2]), fill=(74, 78, 71, 255), font=font)
        last_lbl = str(stops[-1][2])
        draw.text((max(bar_x1 - len(last_lbl) * 6, 80), 37), last_lbl, fill=(74, 78, 71, 255), font=font)
        buf = BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    row_h = 19
    w = 220
    h = max(24, 8 + len(items) * row_h)
    img = Image.new("RGBA", (w, h), (251, 250, 247, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()
    y = 4
    for hx, lbl in items:
        draw.rectangle([4, y + 3, 16, y + 15], fill=_hex_to_rgba(hx, 255), outline=(26, 28, 25, 55))
        draw.text((24, y + 3), lbl[:30], fill=(26, 28, 25, 255), font=font)
        y += row_h
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _sample_raster_lonlat(path: Path, lon: float, lat: float) -> Optional[float]:
    if not path.exists():
        return None
    with rasterio.open(path) as ds:
        if ds.crs and ds.crs.to_string() != "EPSG:4326":
            tr = Transformer.from_crs("EPSG:4326", ds.crs, always_xy=True)
            x, y = tr.transform(lon, lat)
        else:
            x, y = lon, lat
        b = ds.bounds
        if not (b.left <= x < b.right and b.bottom < y <= b.top):
            return None
        val = float(next(ds.sample([(x, y)]))[0])
        if not np.isfinite(val):
            return None
        if ds.nodata is not None and val == float(ds.nodata):
            return None
        return val


@app.get("/wms")
def wms_endpoint(request: Request):
    params = {k.upper(): v for k, v in request.query_params.items()}
    req = params.get("REQUEST", "").upper()
    version = params.get("VERSION", "1.3.0")
    base_url = str(request.base_url).rstrip("/") + "/wms"

    if req == "GETCAPABILITIES":
        xml = _wms_capabilities(base_url, version)
        return Response(content=xml, media_type="text/xml")

    if req == "GETLEGENDGRAPHIC":
        layer = params.get("LAYER") or params.get("LAYERS", "")
        png = _LEGEND_CACHE.get(layer)
        if png is None:
            png = _render_legend_png(layer)
            _LEGEND_CACHE[layer] = png
        return Response(
            content=png,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    if req == "GETMAP":
        layer_param = params.get("LAYERS", "")
        layer_names = [x.strip() for x in layer_param.split(",") if x.strip()]
        if not layer_names:
            raise HTTPException(400, "Missing LAYERS parameter")
        layer_name = layer_names[0]
        info = LOCAL_LAYERS.get(layer_name)
        if not info:
            raise HTTPException(404, f"Layer not found: {layer_name}")
        path_str = info["path"]
        if not Path(path_str).exists():
            raise HTTPException(404, f"Raster file missing for {layer_name}")

        crs = (params.get("CRS") or params.get("SRS") or "EPSG:3857").upper()
        if crs == "EPSG:900913":
            crs = "EPSG:3857"
        try:
            width = min(max(int(params.get("WIDTH", "256")), 1), 2048)
            height = min(max(int(params.get("HEIGHT", "256")), 1), 2048)
        except ValueError:
            raise HTTPException(400, "WIDTH and HEIGHT must be integers")
        xmin, ymin, xmax, ymax = _parse_bbox(params.get("BBOX", ""), crs, version)
        transparent = params.get("TRANSPARENT", "TRUE").upper() != "FALSE"

        cache_key = (layer_name, crs, width, height, round(xmin, 6), round(ymin, 6), round(xmax, 6), round(ymax, 6), transparent)
        with _TILE_LOCK:
            cached_png = _TILE_CACHE.get(cache_key)
            if cached_png is not None:
                _TILE_CACHE.move_to_end(cache_key)
                return Response(
                    content=cached_png,
                    media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400", "X-GeoRAG-Cache": "HIT"},
                )

        meta = _load_raster_cached(path_str)
        # Fast short-circuit if requested bbox does not overlap raster bounds
        lb = meta["bounds_by_crs"].get(crs)
        if lb is not None and (xmax <= lb[0] or xmin >= lb[2] or ymax <= lb[1] or ymin >= lb[3]):
            empty_png = _get_empty_png(width, height, transparent)
            return Response(
                content=empty_png,
                media_type="image/png",
                headers={"Cache-Control": "public, max-age=86400", "X-GeoRAG-Cache": "EMPTY"},
            )

        dst_tf = from_bounds(xmin, ymin, xmax, ymax, width, height)
        nodata = meta["nodata"]
        src_dtype = meta["dtype"]
        if np.issubdtype(np.dtype(src_dtype), np.integer):
            dst_nodata = 255 if nodata is None else int(nodata)
            dst_arr = np.full((height, width), dst_nodata, dtype=src_dtype)
            resamp = Resampling.nearest
        else:
            dst_nodata = -9999.0 if nodata is None else float(nodata)
            dst_arr = np.full((height, width), dst_nodata, dtype=np.float32)
            resamp = Resampling.nearest if info["style"]["mode"] in ("categorical", "bitmask") else Resampling.bilinear

        reproject(
            source=meta["array"],
            destination=dst_arr,
            src_transform=meta["transform"],
            src_crs=meta["crs"],
            src_nodata=nodata,
            dst_transform=dst_tf,
            dst_crs=crs,
            dst_nodata=dst_nodata,
            resampling=resamp,
        )

        rgba = _colorize_array(dst_arr, dst_nodata, info["style"])
        if not transparent:
            bg = np.full_like(rgba, 255)
            alpha = rgba[:, :, 3:4] / 255.0
            rgb = (rgba[:, :, :3] * alpha + bg[:, :, :3] * (1.0 - alpha)).astype(np.uint8)
            rgba = np.dstack([rgb, np.full((height, width), 255, dtype=np.uint8)])

        buf = BytesIO()
        Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG", compress_level=1)
        png_bytes = buf.getvalue()

        with _TILE_LOCK:
            _TILE_CACHE[cache_key] = png_bytes
            while len(_TILE_CACHE) > _MAX_TILE_CACHE:
                _TILE_CACHE.popitem(last=False)

        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400", "X-GeoRAG-Cache": "MISS"},
        )

    if req == "GETFEATUREINFO":
        layer_name = (params.get("QUERY_LAYERS") or params.get("LAYERS") or "").split(",")[0].strip()
        info = LOCAL_LAYERS.get(layer_name)
        if not info:
            raise HTTPException(404, f"Unknown layer: {layer_name}")
        crs = (params.get("CRS") or params.get("SRS") or "EPSG:3857").upper()
        if crs == "EPSG:900913":
            crs = "EPSG:3857"
        try:
            width = max(int(params.get("WIDTH", "256")), 1)
            height = max(int(params.get("HEIGHT", "256")), 1)
            px = int(params.get("I") or params.get("X") or "0")
            py = int(params.get("J") or params.get("Y") or "0")
        except ValueError:
            raise HTTPException(400, "WIDTH, HEIGHT, I/X, J/Y must be integers")
        if not (0 <= px < width and 0 <= py < height):
            raise HTTPException(400, f"Pixel ({px}, {py}) out of bounds for {width}x{height}")
        xmin, ymin, xmax, ymax = _parse_bbox(params.get("BBOX", ""), crs, version)
        x = xmin + (px + 0.5) / width * (xmax - xmin)
        y = ymax - (py + 0.5) / height * (ymax - ymin)
        if crs.upper() != "EPSG:4326":
            tr = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
            lon, lat = tr.transform(x, y)
        else:
            lon, lat = x, y

        val = _sample_raster_lonlat(Path(info["path"]), lon, lat)
        label = None
        if val is not None and info["style"]["mode"] == "categorical":
            c = info["style"]["colors"].get(int(round(val)))
            label = c[1] if c else None
        payload = {
            "layer": layer_name,
            "title": info["title"],
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "value": None if val is None else round(val, 4),
            "label": label,
            "unit": info.get("unit"),
            "schema": info.get("schema"),
            "date": info.get("date"),
            "caveat": "Model prediction / prototype GIS layer, not verified ground truth or legal zoning.",
        }
        return JSONResponse(payload)

    raise HTTPException(400, f"Unsupported WMS REQUEST: {req or '(missing)'}")


@app.get("/api/proxy/wms")
async def proxy_wms(request: Request, target: str = Query(..., description="Base URL of verified external WMS")):
    """Strict allowlisted proxy with persistent connection pooling + TTL LRU cache."""
    parsed = urlparse(target)
    if (
        parsed.scheme not in ("http", "https")
        or parsed.hostname not in ALL_PROXY_HOSTS
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise HTTPException(403, f"Host not in verified WMS allowlist: {parsed.hostname}")

    fwd_params = sorted((k, v) for k, v in request.query_params.items() if k != "target")
    sep = "&" if "?" in target else "?"
    url = f"{target}{sep}{urlencode(fwd_params)}" if fwd_params else target
    now = time.monotonic()

    hit = _PROXY_CACHE.get(url)
    if hit is not None and (now - hit[0]) < _PROXY_TTL_SEC:
        _PROXY_CACHE.move_to_end(url)
        return Response(
            content=hit[1],
            status_code=hit[3],
            media_type=hit[2],
            headers={"Cache-Control": "public, max-age=3600", "X-GeoRAG-Cache": "HIT"},
        )

    lock_key = (id(asyncio.get_running_loop()), url)
    lock = _PROXY_INFLIGHT.setdefault(lock_key, asyncio.Lock())
    async with lock:
        hit = _PROXY_CACHE.get(url)
        if hit is not None and (time.monotonic() - hit[0]) < _PROXY_TTL_SEC:
            _PROXY_CACHE.move_to_end(url)
            return Response(
                content=hit[1],
                status_code=hit[3],
                media_type=hit[2],
                headers={"Cache-Control": "public, max-age=3600", "X-GeoRAG-Cache": "HIT"},
            )
        try:
            client = _get_proxy_client()
            resp = await client.get(url)
            if 300 <= resp.status_code < 400:
                raise HTTPException(502, "Upstream WMS redirect blocked by proxy allowlist policy")
            ct = resp.headers.get("Content-Type", "application/octet-stream")
            body = resp.content
            if resp.status_code == 200 and "image" in ct.lower():
                _PROXY_CACHE[url] = (time.monotonic(), body, ct, resp.status_code)
                while len(_PROXY_CACHE) > _MAX_PROXY_CACHE:
                    _PROXY_CACHE.popitem(last=False)
            return Response(
                content=body,
                status_code=resp.status_code,
                media_type=ct,
                headers={"Cache-Control": "public, max-age=3600", "X-GeoRAG-Cache": "MISS"},
            )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(502, f"Upstream WMS error: {type(exc).__name__}: {exc}")
        finally:
            if not lock.locked():
                _PROXY_INFLIGHT.pop(lock_key, None)


@app.get("/api/catalog")
def api_catalog(request: Request):
    base = str(request.base_url).rstrip("/")
    return build_public_catalog(base)


@app.get("/api/stats")
def api_stats():
    def read_csv(p: Path) -> List[Dict[str, str]]:
        if not p.exists():
            return []
        with open(p, "r", encoding="utf-8-sig") as fh:
            return list(csv.DictReader(fh))

    def _safe_float(val: Any) -> float:
        try:
            return float(val)
        except (TypeError, ValueError):
            return 0.0

    def read_json(p: Path) -> Optional[Dict[str, Any]]:
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    val_path = PORTAL_DIR / "data" / "derived_validation.json"
    derived = read_json(val_path) or {}
    rag_eval_path = PORTAL_DIR / "data" / "rag_eval_report.json"
    rag_eval_summary = None
    if rag_eval_path.exists():
        raw_re = read_json(rag_eval_path) or {}
        rag_eval_summary = {
            "corpus_chunks": raw_re.get("corpus_chunks"),
            "benchmark_queries": raw_re.get("benchmark_queries"),
            "modes": {
                k: {
                    "doc_hit_rate_at_5": v["doc_hit_rate_at_5"],
                    "mrr_at_5": v["mrr_at_5"],
                    "precision_at_5": v["precision_at_5"],
                }
                for k, v in raw_re.get("modes", {}).items()
            },
        }
    def resolve_benchmark(*candidates: Path) -> Path:
        for c in candidates:
            if c.exists():
                return c
        return candidates[0]

    transformer_rows = read_csv(
        resolve_benchmark(
            BENCHMARKS_DIR / "Transformer_Comparison.csv",
            HANDOFF_DIR / "Transformer_Comparison.csv",
        )
    )
    transformer_rows.sort(key=lambda r: _safe_float(r.get("oa")), reverse=True)
    uncertainty_eval = read_json(
        resolve_benchmark(
            BENCHMARKS_DIR / "uncertainty_evaluation.json",
            HANDOFF_DIR / "04_Portal_Demo" / "uncertainty_evaluation.json",
        )
    )
    change_eval = read_json(
        resolve_benchmark(
            BENCHMARKS_DIR / "change_evaluation.json",
            HANDOFF_DIR / "04_Portal_Demo" / "change_evaluation.json",
        )
    )
    return {
        "comparison": read_csv(PORTAL_DIR / "data" / "ml" / "comparison.csv"),
        "per_class": read_csv(ML_DIR / "per_class.csv"),
        "urban_growth": read_csv(ML_DIR / "urban_growth_summary.csv"),
        "transitions": read_csv(ML_DIR / "transition_areas.csv"),
        "derived_validation": derived.get("temporal_residual_hybrid", {}).get("validation", {}),
        "rag_eval": rag_eval_summary,
        "transformer_comparison": {
            "subset_pixels": 20000,
            "scope": "Identical 20,000 patch-valid held-out pixels. Compact CPU configs for DLA-LViT, Swin, and MTS; frozen Prithvi-EO 2.0 300M backbone.",
            "rows": transformer_rows,
        } if transformer_rows else None,
        "uncertainty_evaluation": uncertainty_eval,
        "change_evaluation": change_eval,
    }


@app.get("/api/assess")
def api_assess(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    question: Optional[str] = Query(None),
    top_k: int = Query(5, ge=1, le=10),
):
    # 1. Sample trained temporal_residual_hybrid ML predictions (Track B: 1=Built-up,2=Vegetation,3=Water,4=Open Land)
    clean_names = {1: "Built-up", 2: "Vegetation", 3: "Water", 4: "Open Land"}
    ml_years: Dict[str, Any] = {}
    for y in (2015, 2020, 2025):
        v = _sample_raster_lonlat(ML_DIR / f"lulc_{y}.tif", lon, lat)
        cid = int(round(v)) if v is not None else None
        col_info = TRACK_B_COLORS.get(cid) if cid is not None else None
        ml_years[str(y)] = {
            "class_id": cid,
            "class_name": clean_names.get(cid, "Outside / NoData") if cid is not None else "Outside / NoData",
            "color": col_info[0] if col_info else "#64748b",
        }

    # Transition 2015 -> 2025
    c15, c25 = ml_years["2015"]["class_name"], ml_years["2025"]["class_name"]
    if ml_years["2015"]["class_id"] is not None and ml_years["2025"]["class_id"] is not None:
        transition_summary = "Unchanged" if c15 == c25 else f"{c15} -> {c25}"
    else:
        transition_summary = "No shared ML coverage at this coordinate"

    # Per-class recall lookup from benchmark
    recall_map: Dict[str, float] = {}
    pc_csv = ML_DIR / "per_class.csv"
    if pc_csv.exists():
        with open(pc_csv, "r", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                recall_map[r["class_name"]] = round(float(r["recall"]), 4)
    c25_recall = recall_map.get(c25)

    # 2. Sample Factor_Maps & GeoRAG_Vijayawada/gis rasters (separate schema!)
    gis_factors = {
        "elevation_m": _sample_raster_lonlat(FACTOR_DIR / "elevation.tif", lon, lat),
        "slope_deg": _sample_raster_lonlat(FACTOR_DIR / "slope.tif", lon, lat),
        "ndvi_2015": _sample_raster_lonlat(FACTOR_DIR / "ndvi.tif", lon, lat),
        "population_density_2015": _sample_raster_lonlat(FACTOR_DIR / "population_density.tif", lon, lat),
        "distance_roads_2020_m": _sample_raster_lonlat(PORTAL_DIR / "data" / "factors" / "road_distance_2020.tif", lon, lat),
        "distance_roads_2025_m": _sample_raster_lonlat(PORTAL_DIR / "data" / "factors" / "road_distance_2025.tif", lon, lat),
        "distance_roads_m_osm2026": _sample_raster_lonlat(GIS_DIR / "rasters" / "distance_roads.tif", lon, lat),
        "distance_rivers_m_osm2026": _sample_raster_lonlat(GIS_DIR / "rasters" / "distance_rivers.tif", lon, lat),
        "distance_canals_m_osm2026": _sample_raster_lonlat(GIS_DIR / "rasters" / "distance_canals.tif", lon, lat),
        "distance_water_2015_m": _sample_raster_lonlat(GIS_DIR / "rasters" / "distance_water_2015.tif", lon, lat),
        "distance_water_2020_m": _sample_raster_lonlat(PORTAL_DIR / "data" / "factors" / "water_distance_2020.tif", lon, lat),
        "distance_water_2025_m": _sample_raster_lonlat(PORTAL_DIR / "data" / "factors" / "water_distance_2025.tif", lon, lat),
        "distance_water_osm_m_2026": _sample_raster_lonlat(GIS_DIR / "rasters" / "distance_water_osm.tif", lon, lat),
        "distance_builtup_2015_m": _sample_raster_lonlat(FACTOR_DIR / "distance_builtup.tif", lon, lat),
    }
    gis_factors = {k: (None if v is None else round(v, 3)) for k, v in gis_factors.items()}

    def _dist_delta(d_from: Optional[float], d_to: Optional[float]) -> Optional[float]:
        if d_from is None or d_to is None:
            return None
        return round(d_to - d_from, 3)

    factor_deltas = {
        "road_distance_2020_to_2025_m": _dist_delta(
            gis_factors["distance_roads_2020_m"], gis_factors["distance_roads_2025_m"]
        ),
        "water_distance_2020_to_2025_m": _dist_delta(
            gis_factors["distance_water_2020_m"], gis_factors["distance_water_2025_m"]
        ),
        "note": "Signed 2025 minus 2020 OSM Euclidean distance (negative = closer). Reflects both real growth and expanded OSM mapping completeness.",
    }

    ref_lulc_val = _sample_raster_lonlat(GIS_DIR / "rasters" / "lulc_2025.tif", lon, lat)
    ref_lulc_id = int(round(ref_lulc_val)) if ref_lulc_val is not None else None
    raw_ref_name = FACTOR_LULC_COLORS.get(ref_lulc_id, (None, "Outside / NoData"))[1] if ref_lulc_id is not None else "Outside / NoData"
    ref_lulc_name = raw_ref_name.split(" ", 1)[1] if ref_lulc_id is not None and " " in raw_ref_name else raw_ref_name

    # 3. Constraint screening flags
    def _flag(name: str) -> Optional[bool]:
        v = _sample_raster_lonlat(GIS_DIR / "constraints" / f"{name}.tif", lon, lat)
        return None if v is None else bool(int(round(v)) == 1)

    flags = {
        "mapped_water": _flag("mapped_water"),
        "water_proximity_review_100m": _flag("water_proximity_review"),
        "steep_slope_review_15deg": _flag("steep_slope_review"),
        "remote_road_review_500m": _flag("remote_road_review"),
    }
    bitmask_val = _sample_raster_lonlat(GIS_DIR / "constraints" / "screening_flags.tif", lon, lat)

    in_aoi = any(v is not None for v in gis_factors.values()) or any(m["class_id"] is not None for m in ml_years.values())

    # 4. Build smart default RAG query from observed spatial evidence (cap length for safety)
    if question and question.strip():
        q = question.strip()[:500]
    else:
        topics = []
        if flags["mapped_water"] or flags["water_proximity_review_100m"]:
            topics.append("buffer distance and restrictions near rivers, canals, lakes and wetlands")
        if flags["steep_slope_review_15deg"]:
            topics.append("hill slope and terrain restrictions for layout and building permission")
        if flags["remote_road_review_500m"]:
            topics.append("minimum access road width and layout approval requirements")
        if not topics:
            topics.append("land-use change, layout rules and building permission requirements in APCRDA Vijayawada")
        q = "What regulations apply to " + " and ".join(topics) + "?"

    # 5. Offline RAG retrieval
    rag_results: List[Dict[str, Any]] = []
    rag_status = "ok"
    retriever = get_retriever()
    if retriever is None:
        rag_status = f"unavailable: {_RETRIEVER_ERR}"
    else:
        try:
            hits = retriever.search(q, top_k)
            for h in hits:
                rag_results.append({
                    "title": h["title"],
                    "file": h["file"],
                    "page": h["page"],
                    "date": h["date"],
                    "document_type": h["document_type"],
                    "extraction": h["extraction"],
                    "url": h["url"],
                    "score": h.get("score"),
                    "semantic_similarity": h.get("semantic_similarity"),
                    "text": str(h.get("text") or "")[:480],
                })
        except Exception as exc:
            rag_status = f"error: {type(exc).__name__}: {exc}"

    ml_payload = {
        "name": "temporal_residual_hybrid",
        "benchmark_oa": 0.9011,
        "benchmark_macro_f1": 0.8883,
        "benchmark_kappa": 0.8325,
        "class_schema": "track_b_hybrid (1=Built-up, 2=Vegetation, 3=Water, 4=Open Land)",
        "predictions": ml_years,
        "transition_2015_2025": transition_summary,
        "class_2025_benchmark_recall": c25_recall,
    }
    flags_payload = {
        "bitmask": None if bitmask_val is None else int(round(bitmask_val)),
        "flags": flags,
        "note": "Prototype screening triggers (100 m water / 15 deg slope / 500 m road), NOT statutory setbacks.",
    }
    synthesis = synthesize_assessment(q, ml_payload, gis_factors, flags_payload, rag_results)

    return {
        "coordinates": {"lat": round(lat, 6), "lon": round(lon, 6)},
        "in_study_area": in_aoi,
        "ml_model": ml_payload,
        "reference_lulc_2025_esri": {
            "class_id": ref_lulc_id,
            "class_name": ref_lulc_name,
            "schema": "factor_lulc_ref (7-class Esri/IO Sentinel-2 10m resampled to 30m)",
        },
        "gis_factors": gis_factors,
        "factor_deltas": factor_deltas,
        "screening_flags": flags_payload,
        "rag": {
            "status": rag_status,
            "question_used": q,
            "evidence_count": len(rag_results),
            "evidence": rag_results,
            "synthesis": synthesis,
        },
        "caveat": (
            "Preliminary academic assessment combining model predictions (not field-verified ground truth), "
            "30 m proxy GIS screening layers (not certified FTL/cadastral/zoning boundaries), and archived "
            "AP/GoI regulatory PDFs (not exhaustive current law)."
        ),
    }


@app.get("/")
def serve_index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico")
def serve_favicon():
    # Return empty 204 to eliminate browser 404 console noise
    return Response(status_code=204)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
