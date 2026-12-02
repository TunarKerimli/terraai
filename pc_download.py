#!/usr/bin/env python3
"""
pc_download.py - Download satellite imagery from Microsoft Planetary Computer.

Give it a location (point + buffer, or bounding box) and a date range; it
searches the STAC catalog, picks the best scenes, clips them to your area,
and writes Cloud-Optimized GeoTIFFs (plus optional RGB previews and NDVI).

Single location:
    python pc_download.py --lat 40.41 --lon 49.87 --buffer-km 5 \
        --start 2025-06-01 --end 2025-08-31

Many locations / dates (CSV):
    python pc_download.py --batch sites.csv

See README.md for all options.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import planetary_computer
import pystac_client
import xarray as xr
from odc.stac import load as odc_load
import rioxarray  # noqa: F401  (registers the .rio accessor)

STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"

log = logging.getLogger("pc_download")

# --------------------------------------------------------------------------
# Collection presets. Add a new entry here to support another collection.
# --------------------------------------------------------------------------
PRESETS: dict[str, dict] = {
    "sentinel-2-l2a": {
        "bands": ["B02", "B03", "B04", "B08"],
        "rgb": ["B04", "B03", "B02"],
        "red": "B04",
        "nir": "B08",
        "resolution": 10,
        "cloud_property": "eo:cloud_cover",
        "cloud_mask_band": "SCL",
        # SCL classes: 0 no data, 1 saturated, 3 cloud shadow, 8/9 cloud, 10 cirrus
        "cloud_mask_values": [0, 1, 3, 8, 9, 10],
    },
    "landsat-c2-l2": {
        "bands": ["blue", "green", "red", "nir08"],
        "rgb": ["red", "green", "blue"],
        "red": "red",
        "nir": "nir08",
        "resolution": 30,
        "cloud_property": "eo:cloud_cover",
        "cloud_mask_band": None,
        "cloud_mask_values": [],
    },
    "sentinel-1-rtc": {
        "bands": ["vv", "vh"],
        "rgb": None,
        "red": None,
        "nir": None,
        "resolution": 10,
        "cloud_property": None,  # radar - clouds don't matter
        "cloud_mask_band": None,
        "cloud_mask_values": [],
    },
    "naip": {
        "bands": ["image"],
        "rgb": None,
        "red": None,
        "nir": None,
        "resolution": 1,
        "cloud_property": None,
        "cloud_mask_band": None,
        "cloud_mask_values": [],
    },
}


@dataclass
class Job:
    """One download request: a place, a time window and how to process it."""

    name: str
    bbox: tuple[float, float, float, float]  # lon_min, lat_min, lon_max, lat_max
    start: str
    end: str
    collection: str = "sentinel-2-l2a"
    bands: list[str] | None = None
    max_cloud: float = 20.0
    max_items: int = 1
    sort: str = "cloud"  # "cloud" or "date"
    mode: str = "each"  # "each" (one file per date) or "composite" (median)
    mask_clouds: bool = False
    resolution: float | None = None
    crs: str | None = None
    ndvi: bool = False
    preview: bool = False
    out_dir: Path = field(default_factory=lambda: Path("output"))


# --------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------
def bbox_from_point(lat: float, lon: float, buffer_km: float) -> tuple[float, ...]:
    """Square bbox of +/- buffer_km around a point (degrees, WGS84)."""
    dlat = buffer_km / 110.574
    dlon = buffer_km / (111.320 * math.cos(math.radians(lat)))
    return (lon - dlon, lat - dlat, lon + dlon, lat + dlat)


def utm_epsg(lon: float, lat: float) -> str:
    zone = int((lon + 180) // 6) + 1
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------
_catalog = None


def catalog():
    global _catalog
    if _catalog is None:
        _catalog = pystac_client.Client.open(
            STAC_URL, modifier=planetary_computer.sign_inplace
        )
    return _catalog


def search_items(job: Job, preset: dict) -> list:
    query = {}
    cloud_prop = preset.get("cloud_property")
    if cloud_prop and job.max_cloud is not None:
        query[cloud_prop] = {"lt": job.max_cloud}

    search = catalog().search(
        collections=[job.collection],
        bbox=list(job.bbox),
        datetime=f"{job.start}/{job.end}",
        query=query or None,
    )
    items = list(search.items())
    log.info("[%s] %d scenes found in %s .. %s", job.name, len(items), job.start, job.end)
    if not items:
        return []

    if job.sort == "cloud" and cloud_prop:
        items.sort(key=lambda it: it.properties.get(cloud_prop, 100))
    else:
        items.sort(key=lambda it: it.datetime)

    if job.max_items and job.max_items > 0:
        items = items[: job.max_items]
    return items


# --------------------------------------------------------------------------
# Load & process
# --------------------------------------------------------------------------
def load_data(job: Job, preset: dict, items: list) -> tuple[xr.Dataset, list[str]]:
    bands = list(job.bands or preset["bands"])
    if job.ndvi:
        for b in (preset.get("red"), preset.get("nir")):
            if b is None:
                raise ValueError(f"NDVI is not defined for {job.collection}")
            if b not in bands:
                bands.append(b)

    load_bands = list(bands)
    mask_band = preset.get("cloud_mask_band")
    if job.mask_clouds and mask_band and mask_band not in load_bands:
        load_bands.append(mask_band)

    lon_c = (job.bbox[0] + job.bbox[2]) / 2
    lat_c = (job.bbox[1] + job.bbox[3]) / 2
    crs = job.crs or utm_epsg(lon_c, lat_c)
    res = job.resolution or preset["resolution"]

    ds = odc_load(
        items,
        bands=load_bands,
        bbox=job.bbox,
        crs=crs,
        resolution=res,
        groupby="solar_day",  # merge tiles from the same overpass
        fail_on_error=False,
    )

    if job.mask_clouds and mask_band:
        bad = ds[mask_band].isin(preset["cloud_mask_values"])
        ds = ds[bands].where(~bad)
    else:
        ds = ds[bands]

    return ds, bands


def add_ndvi(ds: xr.Dataset, preset: dict) -> xr.Dataset:
    red = ds[preset["red"]].astype("float32")
    nir = ds[preset["nir"]].astype("float32")
    ds["NDVI"] = ((nir - red) / (nir + red)).where((nir + red) != 0)
    return ds


def write_geotiff(ds: xr.Dataset, path: Path) -> None:
    arr = ds.to_array("band")
    if np.issubdtype(arr.dtype, np.floating):
        arr = arr.rio.write_nodata(np.nan)
    else:
        arr = arr.rio.write_nodata(0)
    arr.attrs["long_name"] = tuple(str(b) for b in arr["band"].values)
    arr.rio.to_raster(path, driver="COG", compress="DEFLATE")
    log.info("  wrote %s", path)


def write_preview(ds: xr.Dataset, rgb: list[str], path: Path) -> None:
    import matplotlib.pyplot as plt

    stack = np.stack([ds[b].values.astype("float32") for b in rgb], axis=-1)
    valid = np.isfinite(stack) & (stack > 0)
    if not valid.any():
        log.warning("  preview skipped (no valid pixels)")
        return
    lo, hi = np.percentile(stack[valid], [2, 98])
    img = np.clip((stack - lo) / max(hi - lo, 1e-6), 0, 1)
    img[~np.isfinite(img)] = 0
    plt.imsave(path, img)
    log.info("  wrote %s", path)


def run_job(job: Job) -> None:
    if job.collection not in PRESETS:
        raise ValueError(
            f"Unknown collection '{job.collection}'. Add it to PRESETS or pick one of: "
            + ", ".join(PRESETS)
        )
    preset = PRESETS[job.collection]

    items = search_items(job, preset)
    if not items:
        log.warning("[%s] nothing to download - try a wider date range or higher --max-cloud", job.name)
        return

    out = job.out_dir / job.name
    out.mkdir(parents=True, exist_ok=True)

    ds, bands = load_data(job, preset, items)
    rgb = preset.get("rgb")
    can_preview = job.preview and rgb and all(b in bands for b in rgb)

    if job.mode == "composite":
        log.info("[%s] building median composite of %d dates", job.name, ds.sizes["time"])
        comp = ds.median("time", skipna=True)
        if job.ndvi:
            comp = add_ndvi(comp, preset)
        stem = f"{job.collection}_{job.start}_{job.end}_median"
        write_geotiff(comp, out / f"{stem}.tif")
        if can_preview:
            write_preview(comp, rgb, out / f"{stem}_rgb.png")
    else:
        for t in ds.time.values:
            scene = ds.sel(time=t)
            if job.ndvi:
                scene = add_ndvi(scene, preset)
            date = np.datetime_as_string(t, unit="D")
            stem = f"{job.collection}_{date}"
            write_geotiff(scene, out / f"{stem}.tif")
            if can_preview:
                write_preview(scene, rgb, out / f"{stem}_rgb.png")

    meta = {
        "name": job.name,
        "bbox": job.bbox,
        "collection": job.collection,
        "bands": bands,
        "mode": job.mode,
        "items": [
            {
                "id": it.id,
                "datetime": str(it.datetime),
                "cloud_cover": it.properties.get(preset.get("cloud_property") or "", None),
            }
            for it in items
        ],
    }
    (out / "metadata.json").write_text(json.dumps(meta, indent=2, default=str))


# --------------------------------------------------------------------------
# CLI / batch
# --------------------------------------------------------------------------
def job_from_row(row: dict, defaults: Job, index: int) -> Job:
    """Build a Job from a CSV row; empty cells fall back to CLI defaults."""
    r = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}

    if r.get("bbox"):
        bbox = tuple(float(x) for x in r["bbox"].replace(";", ",").split(","))
    elif r.get("lat") and r.get("lon"):
        buf = float(r.get("buffer_km") or 5)
        bbox = bbox_from_point(float(r["lat"]), float(r["lon"]), buf)
    else:
        raise ValueError(f"row {index}: need either 'bbox' or 'lat'+'lon'")

    def pick(key, cast, default):
        return cast(r[key]) if r.get(key) else default

    def as_bool(v: str) -> bool:
        return v.lower() in ("1", "true", "yes", "y")

    return replace(
        defaults,
        name=r.get("name") or f"site_{index:03d}",
        bbox=bbox,
        start=r.get("start") or defaults.start,
        end=r.get("end") or defaults.end,
        collection=r.get("collection") or defaults.collection,
        bands=r["bands"].replace(";", ",").split(",") if r.get("bands") else defaults.bands,
        max_cloud=pick("max_cloud", float, defaults.max_cloud),
        max_items=pick("max_items", int, defaults.max_items),
        mode=r.get("mode") or defaults.mode,
        resolution=pick("resolution", float, defaults.resolution),
        mask_clouds=pick("mask_clouds", as_bool, defaults.mask_clouds),
        ndvi=pick("ndvi", as_bool, defaults.ndvi),
    )


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="Download satellite imagery from Microsoft Planetary Computer.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    loc = p.add_argument_group("location (pick one, or use --batch)")
    loc.add_argument("--lat", type=float, help="Latitude of the centre point")
    loc.add_argument("--lon", type=float, help="Longitude of the centre point")
    loc.add_argument("--buffer-km", type=float, default=5.0, help="Half-width of the box around the point")
    loc.add_argument("--bbox", type=float, nargs=4, metavar=("LON_MIN", "LAT_MIN", "LON_MAX", "LAT_MAX"))
    loc.add_argument("--batch", type=Path, help="CSV file with one location/date window per row")
    loc.add_argument("--name", default=None, help="Output sub-folder name for a single job")

    t = p.add_argument_group("time")
    t.add_argument("--start", help="Start date YYYY-MM-DD")
    t.add_argument("--end", help="End date YYYY-MM-DD")

    d = p.add_argument_group("data")
    d.add_argument("--collection", default="sentinel-2-l2a", choices=list(PRESETS))
    d.add_argument("--bands", nargs="+", help="Bands/assets to download (default: preset bands)")
    d.add_argument("--max-cloud", type=float, default=20.0, help="Max scene cloud cover %%")
    d.add_argument("--max-items", type=int, default=1, help="How many scenes to keep (0 = all)")
    d.add_argument("--sort", choices=["cloud", "date"], default="cloud")
    d.add_argument("--resolution", type=float, help="Output pixel size in CRS units (m for UTM)")
    d.add_argument("--crs", help="Output CRS, e.g. EPSG:32639 (default: local UTM zone)")

    o = p.add_argument_group("processing / output")
    o.add_argument("--mode", choices=["each", "composite"], default="each",
                   help="'each' = one file per date, 'composite' = median of all scenes")
    o.add_argument("--mask-clouds", action="store_true", help="Mask clouds with SCL (Sentinel-2 only)")
    o.add_argument("--ndvi", action="store_true", help="Add an NDVI band")
    o.add_argument("--preview", action="store_true", help="Also save an RGB PNG quicklook")
    o.add_argument("--out-dir", type=Path, default=Path("output"))
    o.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    a = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    defaults = Job(
        name=a.name or "site",
        bbox=(0, 0, 0, 0),
        start=a.start or "",
        end=a.end or "",
        collection=a.collection,
        bands=a.bands,
        max_cloud=a.max_cloud,
        max_items=a.max_items,
        sort=a.sort,
        mode=a.mode,
        mask_clouds=a.mask_clouds,
        resolution=a.resolution,
        crs=a.crs,
        ndvi=a.ndvi,
        preview=a.preview,
        out_dir=a.out_dir,
    )

    jobs: list[Job] = []
    if a.batch:
        with open(a.batch, newline="", encoding="utf-8-sig") as f:
            for i, row in enumerate(csv.DictReader(f), start=1):
                jobs.append(job_from_row(row, defaults, i))
    else:
        if a.bbox:
            bbox = tuple(a.bbox)
        elif a.lat is not None and a.lon is not None:
            bbox = bbox_from_point(a.lat, a.lon, a.buffer_km)
        else:
            log.error("Give --lat/--lon, --bbox, or --batch")
            return 2
        jobs.append(replace(defaults, bbox=bbox))

    failed = 0
    for job in jobs:
        if not job.start or not job.end:
            log.error("[%s] missing start/end date", job.name)
            failed += 1
            continue
        try:
            run_job(job)
        except Exception as e:  # keep going with the rest of a batch
            log.exception("[%s] failed: %s", job.name, e)
            failed += 1

    log.info("done: %d ok, %d failed", len(jobs) - failed, failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
