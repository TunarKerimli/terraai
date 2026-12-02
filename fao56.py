import requests
import math
from datetime import datetime, timedelta

def calculate_et0(lat, lon, date_str):
    """
    FAO-56 Penman-Monteith düsturu ilə ET0 (mm/gün) hesablayır.
    """
    # 1. Open-Meteo API-dən hava məlumatlarını çəkirik
    # (Günəş radiasiyası, temperatur, rütubət, külək)
    url = (
        f"https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}&start_date={date_str}&end_date={date_str}"
        f"&daily=temperature_2m_max,temperature_2m_min,relative_humidity_2m_mean,"
        f"wind_speed_10m_max,shortwave_radiation_sum"
        f"&timezone=auto"
    )
    
    response = requests.get(url)
    data = response.json()
    
    if "daily" not in data:
        raise Exception("Hava məlumatları alına bilmədi.")
        
    daily = data["daily"]
    
    t_max = daily["temperature_2m_max"][0]
    t_min = daily["temperature_2m_min"][0]
    rh_mean = daily["relative_humidity_2m_mean"][0]
    u_10 = daily["wind_speed_10m_max"][0] # m/s (10 metr hündürlükdə)
    rs = daily["shortwave_radiation_sum"][0] # MJ/m2/gun
    
    # Əgər məlumat çatışmazsa, default dəyərlər
    if t_max is None or t_min is None:
        raise Exception("Seçilmiş tarix üçün hava məlumatı yoxdur. Keçmiş tarix seçin.")
        
    # 2. FAO-56 Riyazi Hesablamalar
    t_mean = (t_max + t_min) / 2.0
    
    # Küləyin 10m-dən 2m-ə çevrilməsi
    u_2 = u_10 * (4.87 / math.log(67.8 * 10 - 5.42))
    
    # Doymuş buxar təzyiqi (es) və Real buxar təzyiqi (ea)
    def e_sat(t):
        return 0.6108 * math.exp((17.27 * t) / (t + 237.3))
        
    e_s = (e_sat(t_max) + e_sat(t_min)) / 2.0
    e_a = (rh_mean / 100.0) * e_s
    
    # Buxar təzyiqi əyrisinin mailliyi (Delta)
    delta = (4098 * e_sat(t_mean)) / ((t_mean + 237.3) ** 2)
    
    # Atmosfer təzyiqi (P) və Psixrometrik sabit (Gamma)
    # Oğuz rayonunun təxmini hündürlüyü ~600m
    elevation = 600
    p = 101.3 * (((293 - 0.0065 * elevation) / 293) ** 5.26)
    gamma = 0.000665 * p
    
    # Xalis radiasiya (Rn)
    # Open-Meteo Rs-i MJ/m2 kimi verir, lakin bizə MJ/m2/gun lazımdır
    # Rs artıq günlük cəmi (MJ/m2/gun) olaraq gəlir.
    albedo = 0.23
    rns = (1 - albedo) * rs
    
    # Uzun dalğalı radiasiya (Rnl) - sadələşdirilmiş
    stefan_boltzmann = 4.903e-9
    t_max_k = t_max + 273.16
    t_min_k = t_min + 273.16
    rnl = stefan_boltzmann * (((t_max_k**4) + (t_min_k**4)) / 2) * (0.34 - 0.14 * math.sqrt(e_a))
    
    rn = rns - rnl
    
    # Torpaq istilik axını (G) - gündəlik hesablamada 0 qəbul edilir
    g = 0
    
    # 3. Yekun ET0 Hesablanması (Penman-Monteith)
    numerator = (0.408 * delta * (rn - g)) + (gamma * (900 / (t_mean + 273)) * u_2 * (e_s - e_a))
    denominator = delta + (gamma * (1 + 0.34 * u_2))
    
    et0 = numerator / denominator
    
    return {
        "date": date_str,
        "et0_mm": round(max(et0, 0), 2), # Mənfi olmaz
        "temp_mean": round(t_mean, 1),
        "wind_speed": round(u_2, 1),
        "humidity": rh_mean,
        "radiation": rs
    }

if __name__ == "__main__":
    # Oğuz rayonunun koordinatları
    lat = 41.07
    lon = 47.45
    
    # Dünənki tarixi götürürük (çünki sabahkı proqnoz dəyişə bilər)
    yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
    
    print(f"Oğuz rayonu üçün FAO-56 Hesablaması ({yesterday}):")
    result = calculate_et0(lat, lon, yesterday)
    
    print(f"Temperatur: {result['temp_mean']} °C")
    print(f"Külək (2m): {result['wind_speed']} m/s")
    print(f"Rütubət: {result['humidity']} %")
    print(f"Günəş Radiasiyası: {result['radiation']} MJ/m²")
    print("-" * 30)
    print(f"ET0 (İstinad Evapotranspirasiya): {result['et0_mm']} mm/gün")