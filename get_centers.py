import geopandas as gpd

zones = {
    "Şimal Yüksək Dağlıq Zonası": "oguz_shimal_real.geojson",
    "Mərkəzi Vadi Zonası": "oguz_merkez_real.geojson",
    "Cənub Alçaq Dağlıq Zonası": "oguz_cenub_real.geojson"
}

print("Zonaların mərkəz koordinatları hesablanır...\n")

for name, file in zones.items():
    try:
        gdf = gpd.read_file(file)
        # Həndəsi mərkəzi (centroid) tapırıq
        center = gdf.geometry.unary_union.centroid
        print(f"{name}:")
        print(f"  lat: {center.y:.6f}, lon: {center.x:.6f}\n")
    except Exception as e:
        print(f"{name} oxunarkən xəta: {e}")