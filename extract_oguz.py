import json
import os

input_file = "geoBoundaries-AZE-ADM2.geojson"
output_file = "oguz.geojson"

if not os.path.exists(input_file):
    print(f"Xəta: '{input_file}' faylı tapılmadı.")
else:
    print("Fayl oxunur, gözləyin...")
    
    # Faylı sadə JSON kimi oxuyuruq
    with open(input_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    oguz_features = []
    
    # Bütün rayonların siyahısına baxırıq
    for feature in data['features']:
        props = feature['properties']
        name = props.get('shapeName', '')
        
        # Əgər adın içində Oğuz və ya Oghuz varsa, onu götürürük
        if 'Oğuz' in name or 'Oghuz' in name:
            oguz_features.append(feature)
            print(f"Tapıldı: {name}")
    
    if not oguz_features:
        print("Oğuz tapılmadı! Fayldakı ilk 10 rayonun adı:")
        for i in range(min(10, len(data['features']))):
            print(data['features'][i]['properties'].get('shapeName'))
    else:
        # Yeni GeoJSON faylını yaradırıq
        new_geojson = {
            "type": "FeatureCollection",
            "features": oguz_features
        }
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(new_geojson, f, ensure_ascii=False, indent=2)
            
        print(f"\n✅ Uğurlu! '{output_file}' faylı yaradıldı.")
        
        # Sərhədləri (Bounding Box) tapmaq üçün koordinatları yoxlayırıq
        coords = oguz_features[0]['geometry']['coordinates'][0]
        lons = [pt[0] for pt in coords]
        lats = [pt[1] for pt in coords]
        
        print(f"\nOğuzun koordinat çərçivəsi:")
        print(f"Qərb (Min Lon): {min(lons):.4f}")
        print(f"Cənub (Min Lat): {min(lats):.4f}")
        print(f"Şərq (Max Lon): {max(lons):.4f}")
        print(f"Şimal (Max Lat): {max(lats):.4f}")