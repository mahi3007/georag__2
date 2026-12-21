# Adding Future WMS & GeoTIFF Layers (GeoRAG-X Portal)

All layer definitions live in **one file**: `portal/wms_catalog.py`.

---

## 1. Running the Portal Locally (Windows PowerShell)

```powershell
# 1. (First time only) Extract trained rasters, compute change maps & SLDs
python portal/prepare_layers.py

# 2. Start the FastAPI WMS + GeoRAG-X Web Portal
uvicorn server:app --app-dir portal --host 127.0.0.1 --port 8000

# 3. Open in browser
# http://127.0.0.1:8000
```

> Direct WMS URL for QGIS / GeoServer testing:  
> `http://127.0.0.1:8000/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities`

---

## 2. Adding a New Local GeoTIFF (e.g., `road_distance_2015.tif`, `ndbi_2025.tif`, Track 1 Transformer output)

1. Place the georeferenced GeoTIFF inside `portal/data/` (or `Factor_Maps/` / `predictions/<model>/`).
2. Add an entry to `LOCAL_LAYERS` in `portal/wms_catalog.py`:
   ```python
   "georag:road_distance_2015": {
       "path": str(FACTOR_DIR / "road_distance_2015.tif"),
       "title": "Distance to Roads (2015)",
       "abstract": "Euclidean distance (m) to historical 2015 road network.",
       "bbox_4326": STUDY_BBOX_4326,
       "schema": "continuous",
       "date": "2015",
       "unit": "metres",
       "style": {"mode": "ramp", "stops": [(0, "#08306b", "0 m"), (500, "#6baed6", "500 m"), (3000, "#f7fbff", "3 km+")]},
   }
   ```
   - **If adding a Track 1 Transformer raster** (`src/predict_lulc.py`), remember Track 1 uses a **different class codebook**: `0=Background, 1=Water, 2=Urban, 3=Soil, 4=Vegetation`. Define a dedicated `TRACK_A_COLORS` dict so colors are never swapped with Track B!
3. Add a matching UI entry inside `build_public_catalog()` (with `layers_by_year` if you have all three years `2015`, `2020`, `2025`).
4. Restart `uvicorn` and refresh the browser.

---

## 3. Adding an External WMS (e.g., Future Authorized APCRDA / APSAC Endpoint)

1. Validate `GetCapabilities` and a live `GetMap` PNG covering `80.55,16.42,80.74,16.60`.
2. Add the hostname to `ALL_PROXY_HOSTS` in `portal/wms_catalog.py` if the server lacks browser CORS headers.
3. Add a layer entry with `"source_type": "external_wms"`, `"status": "verified"`, `"use_proxy": True` (if CORS is missing), exact `"layer_name"`, `"crs"`, `"date"`, and `"attribution"`.

---

## 4. Publishing to GeoServer (Optional)

Drop-in **OGC SLD 1.0** style files are pre-generated in `portal/data/sld/`:
- `lulc_track_b.sld` (Track B ML 4-class palette)
- `lulc_change.sld` (transitions `from*10+to`)
- `urban_expansion.sld`, `vegetation_loss.sld`
- `lulc_factor_ref.sld` (GLC_FCS30D / Esri IO 7-class palette)
- `ndvi.sld`, `elevation.sld`, `slope.sld`, `distance.sld`, `constraint_flag.sld`
