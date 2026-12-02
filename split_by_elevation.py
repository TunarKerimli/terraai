import rasterio
import numpy as np
import json
import geopandas as gpd
from rasterio.features import shapes
from shapely.geometry import shape
from shapely.ops import unary_union

print("DEM faylı oxunur...")
# 1. DEM faylını yükləyirik
with rasterio.open('oguz_dem.tif') as src:
    dem = src.read(1)
    transform = src.transform

# 2. Hündürlük zonalarını təyin edirik
# Zona 3 (Cənub): 0 - 600m
# Zona 2 (Mərkəz): 600 - 1200m
# Zona 1 (Şimal): 1200m-dən yuxarı
classified = np.zeros_like(dem, dtype=np.uint8)
classified[(dem > 0) & (dem <= 600)] = 3
classified[(dem > 600) & (dem <= 1200)] = 2
classified[dem > 1200] = 1

print("Raster zonaları poliqonlara çevrilir...")
zones = {1: [], 2: [], 3: []}

# 3. Rasterı vektor formata (poliqonlara) çeviririk
for geom, value in shapes(classified, transform=transform):
    if value in zones:
        zones[value].append(shape(geom))

# 4. Hər zona üçün birləşdiririk
geom_1 = unary_union(zones[1])
geom_2 = unary_union(zones[2])
geom_3 = unary_union(zones[3])

# 5. Oğuz rayonunun real sərhədləri ilə kəsişdiririk
print("Oğuz sərhədləri ilə kəsişdirilir...")
oguz = gpd.read_file('oguz.geojson')
oguz_boundary = oguz.geometry.unary_union

final_1 = geom_1.intersection(oguz_boundary)
final_2 = geom_2.intersection(oguz_boundary)
final_3 = geom_3.intersection(oguz_boundary)

# 6. Nəticələri GeoJSON kimi yadda saxlayırıq
def save_geojson(geom, name):
    if geom.is_empty: return
    feature = {
        "type": "Feature",
        "properties": {"name": name},
        "geometry": geom.__geo_interface__
    }
    collection = {"type": "FeatureCollection", "features": [feature]}
    with open(f"{name}.geojson", 'w', encoding='utf-8') as f:
        json.dump(collection, f, ensure_ascii=False)

save_geojson(final_1, "oguz_shimal_real")
save_geojson(final_2, "oguz_merkez_real")
save_geojson(final_3, "oguz_cenub_real")

print("✅ Uğurlu! Real relyef zonaları yaradıldı:")
print("1. oguz_shimal_real.geojson")
print("2. oguz_merkez_real.geojson")
print("3. oguz_cenub_real.geojson")