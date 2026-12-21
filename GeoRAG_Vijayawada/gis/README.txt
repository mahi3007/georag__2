VIJAYAWADA GIS DATA AND SCREENING LAYERS
Study area: project rectangle around Vijayawada, Andhra Pradesh, India,
not the official municipality or APCRDA jurisdiction boundary.
All rasters: EPSG:32644 (WGS 84 / UTM 44N), 30 x 30 m cells, 1000 columns,
1200 rows, bounds (xmin, ymin, xmax, ymax): 445500, 1812000, 475500, 1848000 m.
GeoPackage vectors include an extended 6 km source window to limit edge effects.
Open vectors/vijayawada.gpkg in QGIS and select study_area, roads, rivers,
canals, water_bodies and source_buffer layers. Features are clipped/split
OpenStreetMap vector tile geometries, not a complete surveyed road/water inventory.
Vector data CRS: EPSG:32644.

RASTERS
elevation.tif                  SRTM elevation, metres, native ~1 arc-second.
slope.tif                      Horn slope, degrees, from elevation raster.
distance_roads.tif             Metres to motor-road centerlines mapped in OSM.
distance_rivers.tif            Metres to mapped river/stream centerlines.
distance_canals.tif            Metres to mapped canal/drain/ditch centerlines.
distance_water_osm.tif         Metres to mapped water polygons, OSM 2026.
distance_any_water_osm.tif     Minimum of river, canal, water polygon distances.
water_mask_osm.tif             1=mapped OSM water polygon; 0=other area.
distance_water_2015.tif        Distance to 2015 GLC_FCS30D water pixels.
distance_builtup.tif           Distance to 2015 GLC_FCS30D impervious pixels.
lulc_2025.tif                  Esri/Impact Observatory annual 2025 10m land
                               cover nearest-resampled to 30 m and harmonized:
                               1 water, 2 trees, 3 cropland, 4 built-up,
                               5 grass/shrub/rangeland, 6 wetland, 7 bare,
                               8 snow/ice (not present), 255 NoData.
Continuous raster NoData = -9999; binary/categorical NoData = 255.

CONSTRAINTS / SCREENING
constraints/ contains separate flags (1 review, 0 no flag) and a combined bitmask.
The combined values are sums of these bits:
1 = mapped water footprint
2 = within 100 metres of mapped water polygon, river or canal centerline
4 = slope >= 15 degrees
8 = farther than 500 metres from mapped motor road.
These are example project parameters, NOT STATUTORY thresholds or a land
suitability approval. See screening_config.json. The original Andhra Pradesh
layout/building rules differentiate by water-body type, area, location,
surveyed boundary, and other conditions; 30 m measurement is not adequate
to assess a 2 m or 9 m setback. The 100 m layer is a conservative review trigger
only, not the legal no-build area. A 0 bitmask does NOT mean building is allowed.
Use actual Full Tank Level (FTL), certified river boundary, road width/ROW,
local authority boundaries, approved Master Plan/Zonal Development Plan,
notified wetland data and current rules before any real decision.

METHOD
OSM vector tiles at zoom 12 for the 2026-12-14 snapshot were clipped to the
buffer, transformed, rasterized via ALL_TOUCHED, and Euclidean distances
calculated by scipy.ndimage.distance_transform_edt (30 m sampling).
Generalized map tiles omit many minor streets and smaller waterways,
may not map all water surfaces, and do not encode legal bank/FTL boundaries.
Distances may be affected by features beyond the 6 km source window.
Slope is terrain derivative and not a geotechnical assessment.
Road/river/water vector data are much newer than 2015 LULC; do not use as
historical predictors without replacing with historical snapshots.
Source data and processing inherited from the previous Factor Maps package
where indicated. Source geometry count and raster validation statistics:
gis_metadata.json.

ATTRIBUTION
Roads, rivers, canals, water polygons: © OpenStreetMap contributors,
Open Database License (ODbL): https://www.openstreetmap.org/copyright
OSM-derived database in vectors/vijayawada.gpkg (except project-defined
AOI and buffer) is distributed under ODbL. Retain attribution and comply
with license terms for downstream derived databases and maps.
https://opendatacommons.org/licenses/odbl/1-0/
OpenFreeMap vector tile source: snapshot 20261214_190122_pt, zoom 12;
https://tiles.openfreemap.org/planet/20261214_190122_pt/{z}/{x}/{y}.pbf
SRTM DEM: NASA/USGS, AWS Terrain Tiles N16E080.
https://elevation-tiles-prod.s3.amazonaws.com/skadi/N16/N16E080.hgt.gz
GLC_FCS30D: Liu, Zhang et al. CC BY 4.0, DOI 10.5281/zenodo.15063683
https://doi.org/10.5281/zenodo.15063683
2015 adaptation accessed via Natural Capital Alliance COG:
https://data.naturalcapitalalliance.stanford.edu/download/collaborator-data/lulc_glc_fcs30d_jjohnson/lulc_glc_fcs30d_2011_2020/lulc_glc_fcs30d_2015.tif
Esri/Impact Observatory 2025 Sentinel-2 10 m LULC:
https://livingatlas.arcgis.com/landcoverexplorer/
https://ic.imagery1.arcgis.com/arcgis/rest/services/Sentinel2_10m_LandCover/ImageServer
