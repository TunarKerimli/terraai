import geopandas as gpd
import json
import os
from shapely.geometry import mapping

def merge_geometries(gdf):
    if hasattr(gdf, "union_all"):
        return gdf.union_all()
    if hasattr(gdf.geometry, "union_all"):
        return gdf.geometry.union_all()
    return gdf.unary_union

# 1. Bərdə rayonunun sərhədini tap və oxu
barda_geom = None

for path in ["barda_real.geojson", os.path.join("data", "barda_boundary.json")]:
    if os.path.exists(path):
        try:
            gdf_b = gpd.read_file(path).to_crs("EPSG:4326")
            gdf_b = gdf_b[gdf_b.geometry.notna() & (~gdf_b.geometry.is_empty)]
            if len(gdf_b) > 0:
                barda_geom = merge_geometries(gdf_b)
                print("Sərhəd faylından götürüldü:", path)
                break
        except Exception as e:
            print("Xəta:", path, e)

if barda_geom is None and os.path.exists("geoBoundaries-AZE-ADM2.geojson"):
    adm2 = gpd.read_file("geoBoundaries-AZE-ADM2.geojson").to_crs("EPSG:4326")
    mask = adm2.apply(
        lambda r: "barda" in str(r.to_dict()).lower() or "bərdə" in str(r.to_dict()).lower(),
        axis=1
    )
    barda_sub = adm2[mask]
    if len(barda_sub) > 0:
        barda_geom = merge_geometries(barda_sub)
        print("Bərdə sərhədi geoBoundaries-AZE-ADM2.geojson faylından tapıldı.")

if barda_geom is None:
    raise RuntimeError("Bərdə sərhədi tapılmadı! barda_real.geojson və ya data/barda_boundary.json faylını yoxlayın.")

# 2. Parquet və ya böyük GeoJSON faylını oxu
if os.path.exists("2025_N40E047.parquet"):
    fields = gpd.read_parquet("2025_N40E047.parquet").to_crs("EPSG:4326")
else:
    fields = gpd.read_file("barda_delineation.geojson").to_crs("EPSG:4326")

fields = fields[fields.geometry.notna() & (~fields.geometry.is_empty)]

# 3. Sərhəd daxilinə kəs
fields_barda = fields[fields.intersects(barda_geom)].copy()
fields_barda = gpd.clip(fields_barda, barda_geom)
fields_barda = fields_barda[fields_barda.geometry.notna() & (~fields_barda.geometry.is_empty)]

# 4. Kiçik səs-küy poliqonlarını təmizlə və sadələşdir
fields_utm = fields_barda.to_crs("EPSG:32638")
fields_barda = fields_barda[fields_utm.geometry.area >= 2000].copy()
fields_barda["geometry"] = fields_barda.geometry.simplify(0.00003, preserve_topology=True)
fields_barda = fields_barda[fields_barda.geometry.notna() & (~fields_barda.geometry.is_empty)]

def round_coords(coords):
    if not coords:
        return coords
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], 5), round(coords[1], 5)]
    return [round_coords(c) for c in coords]

prop_cols = [c for c in ["id", "confidence", "area"] if c in fields_barda.columns]
features = []

for _, row in fields_barda.iterrows():
    geom = row.geometry
    if geom is None or geom.is_empty:
        continue
    raw_geom = mapping(geom)
    if "coordinates" in raw_geom:
        raw_geom["coordinates"] = round_coords(raw_geom["coordinates"])
    props = {}
    for c in prop_cols:
        val = row[c]
        if val is not None and str(val) != "nan":
            props[c] = val.item() if hasattr(val, "item") else val
    features.append({
        "type": "Feature",
        "properties": props,
        "geometry": raw_geom
    })

geojson_dict = {
    "type": "FeatureCollection",
    "features": features
}

with open("barda_delineation.geojson", "w", encoding="utf-8") as f:
    json.dump(geojson_dict, f, separators=(",", ":"))

print("Yeni barda_delineation.geojson hazırdır! Sahə sayı:", len(features))