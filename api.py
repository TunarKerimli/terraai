from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import pystac_client
import planetary_computer
import odc.stac
import numpy as np
from datetime import datetime, timedelta
import uvicorn

# Sizin mövcud FAO-56 modulunuz
from fao56 import calculate_et0

app = FastAPI(title="Terra AI - Planetary Computer 7-Index Engine")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Sizin mövcud FAO-56 modulunuz
from fao56 import calculate_et0

app = FastAPI(title="Terra AI - Planetary Computer 7-Index Engine")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class Location(BaseModel):
    lat: float
    lon: float
    zone: str
    crop: str | None = "Fındıq / Gilas"


def safe_div(num: np.ndarray, den: np.ndarray, eps: float = 1e-6) -> np.ndarray:
    denom = np.where(np.abs(den) < eps, np.nan, den)
    return num / denom


def summarize_index(arr: np.ndarray, mask: np.ndarray) -> dict:
    vals = arr[mask]
    vals = vals[np.isfinite(vals)]
    if vals.size == 0:
        return {"mean": None, "min": None, "max": None}
    return {
        "mean": round(float(np.mean(vals)), 3),
        "min": round(float(np.min(vals)), 3),
        "max": round(float(np.max(vals)), 3),
    }


@app.post("/analyze")
def analyze_location(loc: Location):
    try:
        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        # 1. PEYK MƏLUMATLARININ ÇƏKİLMƏSİ (Microsoft Planetary Computer / STAC)
        catalog = pystac_client.Client.open(
            "https://planetarycomputer.microsoft.com/api/stac/v1",
            modifier=planetary_computer.sign_inplace,
        )

        buffer = 0.02  # ~2km radius
        bbox = [loc.lon - buffer, loc.lat - buffer, loc.lon + buffer, loc.lat + buffer]

        search = catalog.search(
            collections=["sentinel-2-l2a"],
            bbox=bbox,
            datetime=f"{start_date.strftime('%Y-%m-%d')}/{end_date.strftime('%Y-%m-%d')}",
            query={"eo:cloud_cover": {"lt": 15}},
        )

        items = list(search.items())
        if not items:
            return {
                "status": "error",
                "message": "Son 60 gün ərzində buludsuz (15%-dən az) peyk şəkli tapılmadı.",
            }

        # Ən son və bulud faizi aşağı olan şəkilləri seçirik (dərmanlama/dinamika müqayisəsi üçün ilk 2-ni saxlayırıq)
        items.sort(key=lambda x: (x.datetime, -x.properties.get("eo:cloud_cover", 100)), reverse=True)
        best_item = items[0]
        prev_item = items[1] if len(items) > 1 else None

        # 7 indeks üçün lazım olan zolaqlar: B02 (Blue), B03 (Green), B04 (Red), B08 (NIR), B11 (SWIR1), SCL
        bands = ["B02", "B03", "B04", "B08", "B11", "SCL"]

        ds = odc.stac.load(
            [best_item],
            bands=bands,
            bbox=bbox,
            resolution=10,
            fail_on_error=False,
        )

        # 2. BULUD MASKASI VƏ HARMONİZASİYA OFSET DÜZƏLİŞİ
        scl = ds["SCL"].values
        cloud_mask = np.isin(scl, [0, 3, 8, 9, 10, 11])
        valid_mask = ~cloud_mask

        # Sentinel-2 L2A (Collection 3 / >= 2022-01-25) ofseti 1000-dir, reflektansa çevirmək üçün / 10000
        offset = 1000.0 if best_item.datetime.year >= 2022 else 0.0

        blue = np.maximum((ds["B02"].values.astype("float32") - offset) / 10000.0, 0.0)
        green = np.maximum((ds["B03"].values.astype("float32") - offset) / 10000.0, 0.0)
        red = np.maximum((ds["B04"].values.astype("float32") - offset) / 10000.0, 0.0)
        nir = np.maximum((ds["B08"].values.astype("float32") - offset) / 10000.0, 0.0)
        swir1 = np.maximum((ds["B11"].values.astype("float32") - offset) / 10000.0, 0.0)

        # 3. 7 İNDEKSİN HESABLANMASI
        # NDVI: (NIR - RED) / (NIR + RED)
        ndvi = safe_div(nir - red, nir + red)

        # EVI: 2.5 * (NIR - RED) / (NIR + 6*RED - 7.5*BLUE + 1)
        evi = 2.5 * safe_div(nir - red, nir + 6.0 * red - 7.5 * blue + 1.0)

        # SAVI (L = 0.5): ((NIR - RED) / (NIR + RED + L)) * (1 + L)
        L = 0.5
        savi = safe_div(nir - red, nir + red + L) * (1.0 + L)

        # MSAVI: (2*NIR + 1 - sqrt((2*NIR + 1)^2 - 8*(NIR - RED))) / 2
        msavi_disc = np.maximum((2.0 * nir + 1.0) ** 2 - 8.0 * (nir - red), 0.0)
        msavi = (2.0 * nir + 1.0 - np.sqrt(msavi_disc)) / 2.0

        # NDWI (McFeeters): (GREEN - NIR) / (GREEN + NIR)
        ndwi = safe_div(green - nir, green + nir)

        # NDMI: (NIR - SWIR1) / (NIR + SWIR1)
        ndmi = safe_div(nir - swir1, nir + swir1)

        # BSI: ((SWIR1 + RED) - (NIR + BLUE)) / ((SWIR1 + RED) + (NIR + BLUE))
        bsi = safe_div((swir1 + red) - (nir + blue), (swir1 + red) + (nir + blue))

        # Bitki və ümumi etibarlı maskalar
        veg_mask = valid_mask & np.isfinite(ndvi) & (ndvi > 0.15)
        all_valid = valid_mask & np.isfinite(ndvi)

        if np.sum(all_valid) == 0:
            return {
                "status": "error",
                "message": "Seçilmiş ərazidə buludsuz etibarlı peyk pikseli tapılmadı.",
            }

        # Əsas maska: bitki pikselləri varsa onlar, yoxsa bütün etibarlı piksellər
        target_mask = veg_mask if np.sum(veg_mask) > 0 else all_valid

        indices_summary = {
            "NDVI": summarize_index(ndvi, target_mask),
            "EVI": summarize_index(evi, target_mask),
            "SAVI": summarize_index(savi, target_mask),
            "MSAVI": summarize_index(msavi, target_mask),
            "NDWI": summarize_index(ndwi, target_mask),
            "NDMI": summarize_index(ndmi, target_mask),
            "BSI": summarize_index(bsi, all_valid),  # Torpaq indeksi bütün etibarlı sahə üzrə
        }

        mean_ndvi = indices_summary["NDVI"]["mean"] if indices_summary["NDVI"]["mean"] is not None else 0.2
        mean_evi = indices_summary["EVI"]["mean"] if indices_summary["EVI"]["mean"] is not None else 0.15
        mean_savi = indices_summary["SAVI"]["mean"] if indices_summary["SAVI"]["mean"] is not None else 0.2
        mean_msavi = indices_summary["MSAVI"]["mean"] if indices_summary["MSAVI"]["mean"] is not None else 0.2
        mean_ndwi = indices_summary["NDWI"]["mean"] if indices_summary["NDWI"]["mean"] is not None else 0.0
        mean_ndmi = indices_summary["NDMI"]["mean"] if indices_summary["NDMI"]["mean"] is not None else 0.0
        mean_bsi = indices_summary["BSI"]["mean"] if indices_summary["BSI"]["mean"] is not None else 0.0

        # Əvvəlki çəkilişlə müqayisə (dərmanlama / kəskin eniş analizi üçün)
        ndvi_delta = None
        evi_delta = None
        if prev_item is not None:
            try:
                ds_prev = odc.stac.load(
                    [prev_item],
                    bands=["B02", "B04", "B08", "SCL"],
                    bbox=bbox,
                    resolution=10,
                    fail_on_error=False,
                )
                prev_valid = ~np.isin(ds_prev["SCL"].values, [0, 3, 8, 9, 10, 11])
                p_off = 1000.0 if prev_item.datetime.year >= 2022 else 0.0
                p_b = np.maximum((ds_prev["B02"].values.astype("float32") - p_off) / 10000.0, 0.0)
                p_r = np.maximum((ds_prev["B04"].values.astype("float32") - p_off) / 10000.0, 0.0)
                p_n = np.maximum((ds_prev["B08"].values.astype("float32") - p_off) / 10000.0, 0.0)
                p_ndvi = safe_div(p_n - p_r, p_n + p_r)
                p_evi = 2.5 * safe_div(p_n - p_r, p_n + 6.0 * p_r - 7.5 * p_b + 1.0)
                p_mask = prev_valid & np.isfinite(p_ndvi) & (p_ndvi > 0.15)
                if np.sum(p_mask) > 0:
                    ndvi_delta = round(mean_ndvi - float(np.mean(p_ndvi[p_mask])), 3)
                    evi_delta = round(mean_evi - float(np.mean(p_evi[p_mask])), 3)
            except Exception as prev_err:
                print("Əvvəlki şəkil müqayisə xətası:", prev_err)

        # 4. FAO-56 HAVA VƏ ET0 HESABLAMASI
        today_str = datetime.now().strftime("%Y-%m-%d")
        try:
            weather = calculate_et0(loc.lat, loc.lon, today_str)
            et0 = weather["et0_mm"]
            temp = weather["temp_mean"]
        except Exception as e:
            print("Hava məlumatı alına bilmədi, default istifadə olunur:", e)
            et0 = 4.5
            temp = 20.0

        # FAO-56 standartına əsasən NDVI-dən Bitki Əmsalı (Kc)
        kc = 1.457 * mean_ndvi - 0.1725
        kc = max(0.2, min(kc, 1.2))
        etc = et0 * kc

        if etc < 0.1:
            water_need_text = "Suvarmağa ehtiyac yoxdur"
        else:
            water_need_text = f"{round(etc, 2)} mm / gün"

        # 5. 4 ƏSAS PLAN ÜZRƏ QƏRAR VƏ TÖVSİYƏLƏR
        # A) Yaşıllıq və Sağlamlıq (NDVI, EVI, SAVI, MSAVI, BSI)
        if mean_bsi > 0.12 or mean_ndvi < 0.25:
            veg_label = "Erkən / Açıq Torpaq"
            health_plan = (
                f"Sahədə açıq torpaq təsiri yüksəkdir (BSI: {mean_bsi}, MSAVI: {mean_msavi}). "
                f"Erkən mərhələdə MSAVI və SAVI ({mean_savi}) göstəriciləri əsas götürülməlidir."
            )
        elif mean_ndvi >= 0.6:
            veg_label = "Sıx / Yüksək Sağlamlıq"
            health_plan = (
                f"Bitki örtüyü sıxdır (NDVI: {mean_ndvi}, EVI: {mean_evi}). "
                f"Yüksək biomassada doyma riskinə qarşı EVI və SAVI ilə sağlamlıq izlənməlidir."
            )
        else:
            veg_label = "Orta Sağlamlıq"
            health_plan = (
                f"Orta yaşıllıq səviyyəsi müşahidə olunur (NDVI: {mean_ndvi}, EVI: {mean_evi}, SAVI: {mean_savi})."
            )

        # B) Sulama Planı (NDMI, NDWI, BSI + FAO-56 ETc)
        if mean_ndwi > 0.25:
            irrigation_plan = (
                f"Səth rütubəti / su yığılması yüksəkdir (NDWI: {mean_ndwi}). "
                f"Artıq nəmlik və drenaj riskinə görə sulamanı dayandırın."
            )
        elif mean_ndmi < 0.05:
            irrigation_plan = (
                f"Bitki rütubət indeksi aşağıdır (NDMI: {mean_ndmi}, su stresi riski). "
                f"FAO-56 üzrə tövsiyə olunan sulama: {water_need_text}."
            )
        else:
            irrigation_plan = (
                f"Rütubət balansı qənaətbəxşdir (NDMI: {mean_ndmi}, NDWI: {mean_ndwi}). "
                f"Gündəlik su tələbi: {water_need_text}."
            )

        # C) Gübrələmə Planı (NDVI, EVI, MSAVI + NDMI)
        if mean_ndmi >= 0.05 and (mean_ndvi < 0.45 or mean_evi < 0.30):
            fert_type = "Azot (N) və balanslaşdırılmış mikroelement gübrəsi"
            fert_plan = (
                f"Su stresi aşağı olsa da (NDMI: {mean_ndmi}) yaşıllıq/EVI ({mean_evi}) zəifdir. "
                f"{fert_type} tətbiqi tövsiyə olunur."
            )
        else:
            fert_type = "Fosfor (P) / Kalium (K) dəstəyi (nəzarətli)"
            fert_plan = (
                f"Əsas yaşıllıq və rütubət göstəriciləri stabildir (NDVI: {mean_ndvi}, NDMI: {mean_ndmi}). "
                f"Lokal zəif zonalar varsa {fert_type} ilə yoxlayın."
            )

        # D) Dərmanlama Planı (EVI, NDVI, NDMI + ardıcıl çəkiliş fərqi)
        if (ndvi_delta is not None and ndvi_delta < -0.08) or (evi_delta is not None and evi_delta < -0.07):
            pesticide_plan = (
                f"Son iki peyk çəkilişi arasında kəskin eniş var (ΔNDVI: {ndvi_delta}, ΔEVI: {evi_delta}). "
                f"Zərərverici və ya göbələk xəstəliyi riski səbəbindən sahəyə baxış və lokal dərmanlama planlayın."
            )
        else:
            delta_info = f" (ΔNDVI: {ndvi_delta}, ΔEVI: {evi_delta})" if ndvi_delta is not None else ""
            pesticide_plan = (
                f"Kəskin xəstəlik/zərərverici anomaliyası aşkarlanmayıb{delta_info}. "
                f"Profilaktik monitorinqi davam etdirin."
            )

        moisture_percent = int(max(0, min(100, (mean_ndmi + 1.0) * 50)))

        return {
            "status": "success",
            "zone": loc.zone,
            "satellite_date": best_item.datetime.strftime("%d %B %Y"),
            "previous_satellite_date": prev_item.datetime.strftime("%d %B %Y") if prev_item else None,
            # Köhnə frontend açarları ilə uyğunluq:
            "ndvi": round(mean_ndvi, 2),
            "ndwi": round(mean_ndwi, 2),
            "moisture": f"{moisture_percent}%",
            "veg": veg_label,
            # Tam 7 indeks:
            "indices": indices_summary,
            "et0_mm": round(float(et0), 2),
            "etc_mm": round(float(etc), 2),
            "advice": (
                f"{loc.zone} üzrə NDVI: {round(mean_ndvi, 2)}, EVI: {round(mean_evi, 2)}, "
                f"NDMI: {round(mean_ndmi, 2)}, BSI: {round(mean_bsi, 2)}. "
                f"Sulama: {water_need_text}. Tarix: {best_item.datetime.strftime('%d %B %Y')}."
            ),
            "plans": {
                "vegetation_health": health_plan,
                "irrigation": irrigation_plan,
                "fertilization": fert_plan,
                "pesticide": pesticide_plan,
            },
            "wai_plan": {
                "crop": loc.crop or "Fındıq / Gilas",
                "water": water_need_text,
                "fertilizer": fert_type,
                "pesticide": pesticide_plan,
                "window": f"15 Mart - 5 Aprel (Hava: {temp}°C)",
            },
        }

    except Exception as e:
        print(f"Xəta: {e}")
        return {"status": "error", "message": str(e)}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)