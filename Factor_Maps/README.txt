VIJAYAWADA FACTOR MAPS — GEORAG SPATIAL CHANGE MODEL
Prepared 2026-12-19

CONTENTS
Eleven real geospatial GeoTIFF rasters, derived from publicly available remote-sensing
and geographic data. No random, placeholder or synthetic layers are included.
Additional files: metadata.json (machine-readable layer statistics and class counts),
validation.csv (per-raster checks), and this README.

STUDY AREA / GRID
Vijayawada and surrounding urban expansion area, Andhra Pradesh, India.
A rectangular study area was selected to cover the city and its peri-urban surroundings;
not an official Vijayawada Municipal Corporation administrative boundary.
WGS 84 / UTM zone 44N (EPSG:32644).
Bounds (xmin, ymin, xmax, ymax), metres: 445500, 1812000, 475500, 1848000.
Pixel size: exactly 30 x 30 metres; width 1000 columns, height 1200 rows.
Area: 1080 km². Approximate geographic bounds: longitude 80.49–80.77 E,
latitude 16.39–16.71 N. All 11 GeoTIFFs share the same projection,
affine transform, extent, pixel size, and shape.
Float32 map NoData = -9999; land-cover Byte map NoData = 255.
Validation confirmed 1,200,000 valid pixels in each delivered raster.

FILE / UNIT / METHOD / SOURCE
elevation.tif — metres above SRTM datum; SRTM 1 arc-second elevation tile N16E080,
    bilinearly reprojected to the study grid. Minor negative elevations can occur
    due to DEM uncertainty; not treated as actual excavation depths.
slope.tif — degrees; Horn slope from the above DEM (30 m projected grid).
distance_roads.tif — metres; Euclidean distance from rasterized generalized
    motor-road centre lines (major and minor roads, excluding rail and ferry).
    OpenStreetMap contributors, OpenFreeMap Planet vector tiles at z=12,
    snapshot 2026-12-14; not a historically complete 2015 or 2020 road network.
distance_rivers.tif — metres; Euclidean distance from rasterized mapped river/stream
    centerlines (canals excluded), same OpenStreetMap snapshot.
    Smaller stream features may be absent at the selected tile zoom.
distance_water.tif — metres; Euclidean distance from all 2015 GLC_FCS30D
    mapped surface water, including rivers, lakes and ponds represented at native scale.
distance_builtup.tif — metres; Euclidean distance from 2015 GLC_FCS30D
    mapped impervious surfaces.
    The distance calculations used a 6 km extended raster grid before clipping;
    distance values near the AOI edge (especially far from rivers or water features)
    can be affected by features outside the source window.
population_density.tif — people/km²; WorldPop India 2015 population counts at
    original 30 arc-second (~1 km) resolution, divided by geographic pixel area
    (spherical area approximation), then nearest-neighbor resampled to 30 m.
    The output is a 30 m grid, but this does NOT create 30 m population detail.
ndvi.tif — unitless [-1, 1]; USGS Landsat-8 Collection 2 Level-2 surface reflectance
    for WRS2 path/row 142/049 (2015-01-15, 2015-01-31, 2015-02-16, 2015-03-20).
    Red B4 and NIR B5 reflectance scaled DN*0.0000275-0.2; QA_PIXEL bits 0–5
    excluded (fill, dilated cloud, cirrus, cloud, shadow, snow); negative/out-of-range
    reflectance excluded. NDVI=(NIR-Red)/(NIR+Red); per-pixel median of valid dates.
    The result represents Jan–Mar 2015, not an annual mean or current vegetation.
lulc_2015.tif — class IDs; GLC_FCS30D annual 2015, 30 m land-cover raster.
lulc_2020.tif — class IDs; GLC_FCS30D annual 2020, 30 m land-cover raster.
lulc_2025.tif — class IDs; Esri/Impact Observatory annual 2025 Sentinel-2 10 m
    land-cover raster exported as raw categorical data and nearest-resampled to
    30 m. All LULC maps are harmonized to the following common class definitions.

LULC LEGEND (same codes in 2015, 2020 and 2025)
 1 Water
 2 Trees/forest
 3 Cropland
 4 Built-up
 5 Grass/shrub/rangeland (including sparse vegetation)
 6 Wetland/flooded vegetation
 7 Bare ground
 8 Snow/ice (not present in delivered AOI)
 255 NoData
For GLC_FCS30D, crosswalk:
1 <- 210
2 <- 51,52,61,62,71,72,81,82,91,92
3 <- 10,11,12,20
4 <- 190
5 <- 120,121,122,130,140,150,152,153
6 <- 181,182,183,184,185,186,187
7 <- 200,201,202
8 <- 220
For Esri/Impact Observatory:
1 <- 1; 2 <- 2; 3 <- 5; 4 <- 7; 5 <- 11; 6 <- 4; 7 <- 8; 8 <- 9;
clouds/no-data -> 255.

HOW TO USE / MODEL TRAINING NOTES
1. Extract this ZIP; open the GeoTIFFs in QGIS or load with rasterio.
2. Preserve the grid; use 1–8 as categorical labels in the three LULC rasters.
3. Continuous factors should be scaled or normalized using statistics from
   the training split only; use spatially separated train/validation/test splits.
4. For a baseline 2015->2020 experiment, 2015 water, built-up, NDVI and population
   are time-appropriate, but the road and river maps use 2026 data. Do not use
   the 2026 road network to claim unbiased historical prediction. Replace
   it with a verified historical road network, or exclude it for hindcast tests.
5. 2025 has a different source classification model than 2015/2020. Class codes
   were harmonized, but apparent changes may include classification artifacts.
   Validate 2025 transitions against independent imagery or consistent-label
   ground truth before drawing scientific conclusions. The rasters are ready
   for prototype model preparation, not an independently validated land-use study.
6. For a 2020->2025 prediction, regenerate time-varying factors at 2020 as needed.
   Only the requested single factor set is included here.

SOURCE / ATTRIBUTION (accessed 2026-12-19)
SRTM elevation tile N16E080:
https://elevation-tiles-prod.s3.amazonaws.com/skadi/N16/N16E080.hgt.gz
NASA / USGS SRTM; AWS Terrain Tiles distribution.
https://registry.opendata.aws/terrain-tiles/
Landsat 8 Collection 2 Level 2: U.S. Geological Survey (USGS).
https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products
https://planetarycomputer.microsoft.com/dataset/landsat-c2-l2
Landsat scene IDs (WRS path/row 142/049): LC08_L2SP_142049_20150115_02_T1,
LC08_L2SP_142049_20150131_02_T1, LC08_L2SP_142049_20150216_02_T1,
LC08_L2SP_142049_20150320_02_T1.
GLC_FCS30D: Liu, Zhang and collaborators, Aerospace Information Research Institute,
Chinese Academy of Sciences. CC BY 4.0.
https://doi.org/10.5281/zenodo.15063683
Accessed via Natural Capital Alliance global COG adaptation:
https://data.naturalcapitalalliance.stanford.edu/download/collaborator-data/lulc_glc_fcs30d_jjohnson/lulc_glc_fcs30d_2011_2020/lulc_glc_fcs30d_2015.tif
https://data.naturalcapitalalliance.stanford.edu/download/collaborator-data/lulc_glc_fcs30d_jjohnson/lulc_glc_fcs30d_2011_2020/lulc_glc_fcs30d_2020.tif
Derived via clipping, reprojecting and class harmonization.
2025 land cover: Esri, Impact Observatory, Sentinel-2 10m Annual LULC.
https://livingatlas.arcgis.com/landcoverexplorer/
https://www.arcgis.com/home/item.html?id=e8858597dc3947678d17a4ab8f88705c
https://ic.imagery1.arcgis.com/arcgis/rest/services/Sentinel2_10m_LandCover/ImageServer
ArcGIS exportImage request selected Year=2025 and renderingRule=None.
WorldPop, University of Southampton, and CIESIN Columbia University, 2015 India
2015 population counts, 30 arc-second aggregation. CC BY 4.0.
https://doi.org/10.5258/SOTON/WP00670
https://hub.worldpop.org/geodata/summary?id=31766
https://data.worldpop.org/GIS/Population/Global_2000_2020_1km/2015/IND/ind_ppp_2015_1km_Aggregated.tif
Roads and rivers: © OpenStreetMap contributors, ODbL;
https://www.openstreetmap.org/copyright
OSM-derived vector tiles via OpenFreeMap; snapshot 20261214_190122_pt.
https://tiles.openfreemap.org/planet/20261214_190122_pt/{z}/{x}/{y}.pbf
The two distance rasters derived from these tiles retain this attribution;
redistribute in accordance with applicable OpenStreetMap ODbL requirements.
https://creativecommons.org/licenses/by/4.0/
