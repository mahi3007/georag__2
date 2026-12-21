"""Rebuild vector GIS, distance maps and screening masks from the source tiles
and Factor_Maps outputs used in this package. GDAL Python bindings + numpy/scipy."""
from osgeo import gdal,ogr,osr
from scipy.ndimage import distance_transform_edt
import numpy as np, pathlib, glob, shutil, json, csv, argparse
gdal.UseExceptions()
gdal.SetConfigOption('GDAL_PAM_ENABLED','NO')
P=argparse.ArgumentParser()
P.add_argument('--source-dir',default='raw',help='Directory containing tiles/*.pbf')
P.add_argument('--factor-dir',default='Factor_Maps')
P.add_argument('--out',default=str(pathlib.Path(__file__).resolve().parents[1]/'gis'))
args=P.parse_args()
out=pathlib.Path(args.out)
ras=out/'rasters'; vdir=out/'vectors'; cdir=out/'constraints'
for p in (ras,vdir,cdir): p.mkdir(parents=True,exist_ok=True)
fm=pathlib.Path(args.factor_dir)
for fname in ['elevation','slope','distance_builtup','distance_roads','distance_rivers','distance_water','lulc_2025']:
 src=fm/(fname+'.tif'); target=ras/(fname+'.tif')
 if fname=='distance_water': target=ras/'distance_water_2015.tif'
 shutil.copy2(src,target)
d=gdal.Open(str(ras/'slope.tif')); gt=d.GetGeoTransform(); nx,ny=d.RasterXSize,d.RasterYSize
assert (nx,ny)==(1000,1200) and gt==(445500.0,30.0,0.,1848000.0,0.,-30.0)
wkt=d.GetProjection()
srs=osr.SpatialReference();srs.ImportFromEPSG(32644)
merc=osr.SpatialReference();merc.ImportFromEPSG(3857)
transform=osr.CoordinateTransformation(merc,srs)
pad=200; bg=(gt[0]-pad*30,30,0,gt[3]+pad*30,0,-30)
bx,by=nx+2*pad,ny+2*pad; core=(slice(pad,pad+ny),slice(pad,pad+nx))
xmin,ymax=bg[0],bg[3];xmax=xmin+bx*30;ymin=ymax-by*30
clip=ogr.CreateGeometryFromWkt(f'POLYGON (({xmin} {ymin},{xmax} {ymin},{xmax} {ymax},{xmin} {ymax},{xmin} {ymin}))')
gpkg=vdir/'vijayawada.gpkg'
if gpkg.exists():gpkg.unlink()
db=ogr.GetDriverByName('GPKG').CreateDataSource(str(gpkg))
def layer(name):
 l=db.CreateLayer(name,srs,ogr.wkbUnknown)
 for nm in ['class','name','source','snapshot']:
  l.CreateField(ogr.FieldDefn(nm,ogr.OFTString))
 return l
layers={n:layer(n) for n in ['roads','rivers','canals','water_bodies','study_area','source_buffer']}
def add(l,g,cls,name,source='OpenStreetMap contributors / OpenFreeMap'):
 f=ogr.Feature(l.GetLayerDefn());f.SetGeometry(g);f.SetField('class',cls);f.SetField('name',name or '');f.SetField('source',source);f.SetField('snapshot','2026-12-14' if source.startswith('OpenStreetMap') else '2026-12-19');l.CreateFeature(f)
area=ogr.CreateGeometryFromWkt('POLYGON ((445500 1812000,475500 1812000,475500 1848000,445500 1848000,445500 1812000))')
add(layers['study_area'],area,'study_rectangle','Vijayawada area','Project-defined AOI, not statutory boundary')
add(layers['source_buffer'],clip,'source_buffer','6 km buffer','Project-defined analysis window')
tiles=sorted(glob.glob(str(pathlib.Path(args.source_dir)/'tiles'/'*.pbf')))
assert len(tiles)==30,len(tiles)
for p in tiles:
 z,x,y=map(int,pathlib.Path(p).stem.split('_'))
 ds=gdal.OpenEx(p,gdal.OF_VECTOR,open_options=[f'X={x}',f'Y={y}',f'Z={z}'])
 assert ds
 for src_layer in ('transportation','waterway','water'):
  l=ds.GetLayerByName(src_layer)
  if l is None:continue
  for f in l:
   c=f.GetField('class') or ''
   if src_layer=='transportation':
    if c not in {'motorway','trunk','primary','secondary','tertiary','minor','service'}:continue
    target='roads'
   elif src_layer=='waterway':
    if c in ('river','stream'):target='rivers'
    elif c in ('canal','drain','ditch'):target='canals'
    else:continue
   else:target='water_bodies'
   geom=f.GetGeometryRef()
   if not geom or geom.IsEmpty():continue
   geom=geom.Clone();geom.Transform(transform)
   if not geom.IsValid():geom=geom.MakeValid()
   g=geom.Intersection(clip)
   if g is None or g.IsEmpty():continue
   name=f.GetField('name') if f.GetFieldIndex('name')>=0 else ''
   add(layers[target],g,c,name)
print('vectors', {k:l.GetFeatureCount() for k,l in layers.items()},flush=True)
counts={k:l.GetFeatureCount() for k,l in layers.items()}
def rasterize(layer):
 mem=gdal.GetDriverByName('MEM').Create('',bx,by,1,gdal.GDT_Byte)
 mem.SetGeoTransform(bg);mem.SetProjection(wkt);mem.GetRasterBand(1).Fill(0)
 assert gdal.RasterizeLayer(mem,[1],layer,burn_values=[1],options=['ALL_TOUCHED=TRUE'])==0
 return mem.ReadAsArray().astype(bool)
def write(path,a,desc,unit='m',categorical=False):
 nd=255 if categorical else -9999
 ds=gdal.GetDriverByName('GTiff').Create(str(path),nx,ny,1,gdal.GDT_Byte if categorical else gdal.GDT_Float32,options=['TILED=YES','COMPRESS=DEFLATE','PREDICTOR=2' if categorical else 'PREDICTOR=3'])
 ds.SetGeoTransform(gt);ds.SetProjection(wkt); ds.SetMetadata({'DESCRIPTION':desc,'AREA_OR_POINT':'Area'})
 b=ds.GetRasterBand(1);b.SetNoDataValue(nd);b.SetUnitType(unit);b.WriteArray(a.astype('uint8' if categorical else 'float32'))
 b.ComputeStatistics(False);ds=None
def dist(a):assert a.any();return distance_transform_edt(~a,sampling=(30,30))[core]
road=rasterize(layers['roads']); river=rasterize(layers['rivers']); canal=rasterize(layers['canals']); water=rasterize(layers['water_bodies'])
rd=dist(road); riv=dist(river); can=dist(canal); wd=dist(water)
# Recompute using the same feature classes and common grid rather than assuming input distances.
for name,a in [('distance_roads',rd),('distance_rivers',riv),('distance_canals',can),('distance_water_osm',wd)]:
 write(ras/(name+'.tif'),a,'Euclidean distance to rasterized generalized OSM features, snapshot 2026-12-14; 6 km source window.')
write(ras/'water_mask_osm.tif',water[core],'Rasterized generalized current OSM water polygons; not FTL or official notified wetland boundary.','binary',True)
sl=d.ReadAsArray()
# Cautious water proximity includes mapped water polygons and waterways. This is a screening buffer, not a legal buffer.
near=np.minimum(np.minimum(wd,riv),can)
write(ras/'distance_any_water_osm.tif',near,'Minimum distance to mapped OSM water polygons, mapped river and canal centre lines; not surveyed bank distance.')
cfg={'purpose':'prototype screening; not statutory constraints or legal approval','water_proximity_m':100,'steep_slope_deg':15,'remote_road_m':500,'bits':{'1':'mapped surface water','2':'within 100 m of mapped water or waterway','4':'slope >= 15 degrees','8':'distance to mapped motor road > 500 m'},'notes':'All values are project demonstration parameters; not official legal thresholds. Raster distance uses 30 m cells; 2–9 m statutory buffers cannot be reliably assessed at this scale.'}
flags=[('mapped_water',water[core]),('water_proximity_review',near<=cfg['water_proximity_m']),('steep_slope_review',sl>=cfg['steep_slope_deg']),('remote_road_review',rd>cfg['remote_road_m'])]
combined=np.zeros((ny,nx),dtype='uint8')
for i,(n,mask) in enumerate(flags):
 write(cdir/(n+'.tif'),mask,'1=review flag, 0=not flagged; demonstration only.','binary',True); combined|=(mask.astype('uint8')<<i)
write(cdir/'screening_flags.tif',combined,'Bitmask of four screening flags; not an authorization or statutory exclusion. See screening_config.json.','bitmask',True)
(cdir/'screening_config.json').write_text(json.dumps(cfg,indent=2))
# Ensure all outputs read back on same grid.
stats=[]
for p in sorted(list(ras.glob('*.tif'))+list(cdir.glob('*.tif'))):
 s=gdal.Open(str(p)); assert s.GetGeoTransform()==gt and s.RasterXSize==nx and s.RasterYSize==ny and s.GetSpatialRef().GetAuthorityCode(None)=='32644',p
 a=s.ReadAsArray(); valid=a[a!=s.GetRasterBand(1).GetNoDataValue()]
 stats.append(dict(file=str(p.relative_to(out)),shape=[ny,nx],crs='EPSG:32644',pixel_m=30,valid_pixels=int(valid.size),minimum=float(valid.min()),maximum=float(valid.max())))
(out/'gis_metadata.json').write_text(json.dumps({'aoi_bounds_utm':[445500,1812000,475500,1848000],'crs':'EPSG:32644','vector_counts':counts,'raster_stats':stats,'flagged_percent':{n:round(float(m.mean()*100),3) for n,m in flags}},indent=2))
db=None
print('validated',len(stats),'rasters',flush=True)
