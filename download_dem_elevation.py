import elevation

# Oğuz rayonunun hüdudları: cənub, qərb, şimal, şərq
bounds = (40.796, 47.270, 41.262, 47.650)

print("SRTM DEM yüklənir (MAPZEN)...")
output_path = "oguz_dem.tif"

elevation.clip(
    bounds=bounds,
    output=output_path,
    product="MAPZEN"  # Yenilənmiş məhsul adı
)

print(f"✅ Uğurlu! DEM faylı yaradıldı: {output_path}")