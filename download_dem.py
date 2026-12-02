import shutil
from bmi_topography import Topography
import os

bbox = [40.796, 47.270, 41.262, 47.650]
MY_API_KEY = "eb4a1b61faf4a822367cd418634dad4e" # Bura öz açarını yaz

topo = Topography(
    dem_type="SRTMGL1",
    south=bbox[0], west=bbox[1], north=bbox[2], east=bbox[3],
    output_format="GTiff",
    api_key=MY_API_KEY
)

print("SRTM 30m DEM yüklənir...")
# Fayl yüklənir və onun kompüterdəki tam ünvanı tapılır
dem_path = topo.fetch() 

# Faylı bizim layihə qovluğuna kopyalayırıq
target_path = "oguz_dem.tif"
shutil.copy(dem_path, target_path)

print(f"✅ Uğurlu! DEM faylı yükləndi və 'oguz_dem.tif' kimi layihə qovluğuna kopyalandı.")