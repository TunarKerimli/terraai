import json
from shapely.geometry import shape, box, mapping

# Faylların adları
input_file = "oguz.geojson"

print("Oğuz xəritəsi yüklənir...")
with open(input_file, 'r', encoding='utf-8') as f:
    data = json.load(f)

# Oğuzun həndəsi formasını (polygon) alırıq
oguz_feature = data['features'][0]
oguz_polygon = shape(oguz_feature['geometry'])
bounds = oguz_polygon.bounds

min_lon, min_lat, max_lon, max_lat = bounds

# Zonalar üçün kəsmə xətləri (Enlem / Latitude)
# Şimal və Mərkəz arasındakı xətt (təxmini 41.09)
# Mərkəz və Cənub arasındakı xətt (təxmini 40.95)
split_line_1 = 41.09 
split_line_2 = 40.95

# Kəsmə qutularını (Bounding boxes) yaradırıq
north_box = box(min_lon, split_line_1, max_lon, max_lat)
center_box = box(min_lon, split_line_2, max_lon, split_line_1)
south_box = box(min_lon, min_lat, max_lon, split_line_2)

# Kəsmə əməliyyatını həyata keçiririk (Intersection)
north_zone = oguz_polygon.intersection(north_box)
center_zone = oguz_polygon.intersection(center_box)
south_zone = oguz_polygon.intersection(south_box)

# Nəticələri GeoJSON kimi yadda saxlayırıq
def save_geojson(geom, name):
    if geom.is_empty: return
    feature = {
        "type": "Feature",
        "properties": {"name": name},
        "geometry": mapping(geom)
    }
    collection = {"type": "FeatureCollection", "features": [feature]}
    with open(f"{name}.geojson", 'w', encoding='utf-8') as f:
        json.dump(collection, f, ensure_ascii=False)

save_geojson(north_zone, "oguz_shimal")
save_geojson(center_zone, "oguz_merkez")
save_geojson(south_zone, "oguz_cenub")

print("✅ Zonalar uğurla yaradıldı!")
print("1. oguz_shimal.geojson (Şimal Yüksək Dağlıq)")
print("2. oguz_merkez.geojson (Mərkəzi Vadi)")
print("3. oguz_cenub.geojson (Cənub Alçaq Dağlıq)")