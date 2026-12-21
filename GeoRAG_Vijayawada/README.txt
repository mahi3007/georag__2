GEORAG — VIJAYAWADA GIS + GOVERNMENT RAG DATABASE
Prepared for an academic geospatial decision-support project, 21 Dec 2026.

QUICK START (Windows PowerShell or Command Prompt)
1. Extract this ZIP. Open the GeoRAG_Vijayawada folder in VS Code.
2. Use Python 3.10–3.12 recommended. In a terminal:
       python -m venv .venv
       .venv\Scripts\activate
       python -m pip install -r requirements.txt
3. Try offline retrieval with the included model and database:
       python scripts/query_georag.py "What are the rules for development near rivers and lakes?"
4. Combine evidence with a map point (example only, Vijayawada coordinates):
       python scripts/query_georag.py "What restrictions should I check for this plot?" --lat 16.51 --lon 80.62 --top-k 5
5. For machine-readable retrieval output:
       python scripts/query_georag.py "What is the Full Tank Level rule?" --format json
6. To generate a grounded prompt for your existing Gemini/OpenAI/local LLM:
       python scripts/query_georag.py "What restrictions should I check near a canal?" --format prompt
   Pass the output to your chosen LLM; no model API key or generation service
   is included. Retrieval works offline after dependencies are installed.

FOLDER STRUCTURE
gis/
  vectors/vijayawada.gpkg: roads, rivers, canals, water bodies and AOI.
  rasters/: aligned elevation, slope, distances, masks and 2025 LULC.
  constraints/: four binary screening masks and a combined bitmask.
  source_data/: original generalized OpenStreetMap source tiles.
  gis_metadata.json: grid and feature/raster validation.
  README.txt: layer descriptions, sources, limits and attribution.
documents/
  Original government PDFs from official AP/GoI web portals.
  sources.json: file provenance, dates, URLs, issuing authority, page counts.
  regulatory_reference.csv: historical GO275 water-body clause reference only.
  READ_ME_FIRST.txt: important scope and missing-amendment notes.
rag/
  index.faiss: prebuilt semantic vector index.
  chunks.jsonl: page-linked text chunks in row order matching FAISS.
  knowledge_base.sqlite3: structured chunk lookup and FTS5 full-text index.
  index_manifest.json: chunk counts, PDF indexing/OCR status and methodology.
  model/: local CPU embedding model + tokenizer + model card/license.
scripts/
  query_georag.py: retrieval + GIS point sampling + LLM prompt assembly.
  rag_core.py: reusable embedding and retrieval module.
  build_index.py: rebuild after adding new PDFs/metadata.
  build_gis.py: reproduce project GIS from original OSM tiles and Factor_Maps.

GIS GRID
Vijayawada and peri-urban rectangle, not a legal municipal or cadastral boundary.
WGS 84 / UTM 44N EPSG:32644; 30 m pixels, 1200 rows x 1000 columns.
Open the GeoPackage and GeoTIFFs in QGIS. All raster outputs match the
previous Factor_Maps grid. Distances are planar Euclidean approximations to
rasterized mapped features using an expanded 6 km source window.

RAG WORKFLOW
Question -> MiniLM semantic embedding -> FAISS cosine similarity
         -> SQLite FTS5 keyword ranking -> combined retrieval
         -> evidence text + source URL + PDF page -> optional LLM prompt.
GIS location (optional) -> read distance/slope/mask values -> add to prompt.
Retrieval results are evidence, not generated legal answers. No internet
is needed at query time once dependencies are installed.

IMPORTANT SCIENTIFIC AND REGULATORY LIMITATIONS
* The project-generated screening masks (100 m water proximity, 15 degree
  slope, 500 m road distance) are illustrative flags, NOT legal setbacks.
* Actual water-body rules depend on certified FTL/bank boundaries, water
  body type/size, jurisdiction and amendments. Never apply 2–9 m legal
  buffers from a 30 m raster; obtain higher precision survey data.
* OpenStreetMap (2026 snapshot) is generalized and incomplete, and does
  not establish legal right-of-way or protected wetland/FTL boundaries.
* The included government files are selected originals and amendments, not
  an exhaustive current-law consolidation. A draft plan is included for
  context only. Some later orders including a reported July 2026 amendment
  were not retrieved from an official government portal. Verify the current
  rules and notified parcel zoning before real-world land decisions.
* OCR was used on scanned pages. Verify numerical limits against the PDF.
* The model corpus is in English. Images, blank and non-English pages may
  be excluded, and limitations are recorded in index_manifest.json.
* This is ready for classroom/prototype RAG integration, not an approval
  system or a validated legal/suitability determination.

REBUILD
Add any new verified government PDFs to documents/ and source URL metadata
to sources.json. Install requirements-rebuild.txt and Tesseract OCR on PATH,
then run: python scripts/build_index.py
The GIS builder uses GDAL bindings and SciPy with original Factor_Maps/
from the previous project package. Example (from parent directory):
  python GeoRAG_Vijayawada/scripts/build_gis.py --source-dir GeoRAG_Vijayawada/gis/source_data --factor-dir Factor_Maps --out rebuilt_gis
For reproducibility the original vector PBF tiles are included; the
previous Factor_Maps elevation, slope and other baseline maps are supplied
in gis/rasters as delivered outputs. Review gis/README.txt for licenses.
