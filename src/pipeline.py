"""
Ohio biosolids pipeline
=======================

Downloads every permitted biosolids land-application field published by Ohio EPA,
assigns each one to a USGS HUC-12 subwatershed, checks it against Ohio EPA's
drinking water source protection areas, and loads the results into Postgres/PostGIS.

Four tables are produced:

    fields_current      every active field, with geometry        (replaced each run)
    watershed_loading   acreage per subwatershed                 (replaced each run)
    fields_in_swpa      fields overlapping a protection area     (replaced each run)
    fields_history      dated snapshots, append-only             (grows each run)

The history table is the point of running this on a schedule: Ohio EPA publishes
only the current state, so this is the only record of how it changes.

Run:  python src/pipeline.py
Needs DATABASE_URL in the environment (a .env file locally, a secret in CI).
"""

import os
import time
import json
from datetime import date
from pathlib import Path

import requests
import pandas as pd
import geopandas as gpd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

# --------------------------------------------------------------------------- #
# configuration
# --------------------------------------------------------------------------- #
BIOSOLIDS = ("https://geo.epa.ohio.gov/arcgis/rest/services/"
             "SurfaceWater/Biosolids/MapServer/0/query")
WBD_HU12  = "https://hydro.nationalmap.gov/arcgis/rest/services/wbd/MapServer/6/query"
SWAP      = "https://geo.epa.ohio.gov/arcgis/rest/services/DrinkingWater/SWAP/MapServer"
SWAP_LAYERS = {1: "groundwater", 2: "inland", 3: "lake_erie",
               4: "ohio_river_a", 5: "ohio_river_b"}

OHIO_BBOX = "-84.90,38.35,-80.45,42.40"      # xmin, ymin, xmax, ymax
EQUAL_AREA = 5070                            # NAD83 Conus Albers, metres
ACRES_PER_SQM = 4046.86

# Ohio EPA's own zone names. Tier 1 zones are tight enough that being inside one
# is a meaningful statement; the Ohio River basin-wide zone is excluded because
# its median area is 15 million acres.
TIER1 = ["Groundwater Protection Area", "Emergency Management Zone",
         "Lake Erie-Critical Assessment Zone", "Corridor Management Zone",
         "Ohio River-Zone of Critical Concern"]
TIER2 = ["Source Water Protection Area", "Lake Erie-Potential Influence Zone",
         "Ohio River-Zone of High Concern"]

RAW = Path("data/raw")
SNAPSHOT = date.today().isoformat()


# --------------------------------------------------------------------------- #
# a generic ArcGIS REST reader
# --------------------------------------------------------------------------- #
def fetch_arcgis(url, where="1=1", out_fields="*", page_size=1000,
                 timeout=300, retries=5, **extra):
    """Page through an ArcGIS REST layer and return a GeoDataFrame.

    The offset advances by records actually received rather than requested, so a
    short page never causes records to be skipped. Paging stops when the service
    reports it has sent everything. Timeouts and 5xx responses are retried with a
    growing wait, because public services fail transiently and a weekly job
    should survive that.
    """
    params = {"where": where, "outFields": out_fields,
              "f": "geojson", "resultRecordCount": page_size}
    params.update(extra)

    features, offset = [], 0
    while True:
        params["resultOffset"] = offset

        for attempt in range(retries):
            try:
                resp = requests.get(url, params=params, timeout=timeout)
                if resp.status_code >= 500:
                    raise requests.exceptions.HTTPError(f"HTTP {resp.status_code}")
                break
            except (requests.exceptions.ReadTimeout,
                    requests.exceptions.ConnectionError,
                    requests.exceptions.HTTPError) as e:
                if attempt == retries - 1:
                    raise
                wait = 5 * (attempt + 1)
                print(f"    [{e}; retry {attempt + 1} in {wait}s]", flush=True)
                time.sleep(wait)

        if "json" not in resp.headers.get("content-type", "").lower():
            raise RuntimeError(f"HTTP {resp.status_code}, not JSON:\n{resp.text[:300]}")
        data = resp.json()
        if "error" in data:
            raise RuntimeError(f"Service error: {data['error']}")

        batch = data.get("features", [])
        if not batch:
            break
        features.extend(batch)
        offset += len(batch)
        print(f"    {offset:,}", end="\r", flush=True)
        if not data.get("exceededTransferLimit"):
            break

    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    gdf.columns = [c.lower() for c in gdf.columns]
    return gdf


# --------------------------------------------------------------------------- #
# extract
# --------------------------------------------------------------------------- #
def expected_count():
    """Ask the service how many records exist, so the download can be verified."""
    r = requests.get(BIOSOLIDS, params={"where": "1=1", "returnCountOnly": "true",
                                        "f": "json"}, timeout=60)
    return r.json()["count"]


def extract_biosolids():
    print("Biosolids fields")
    total = expected_count()
    gdf = fetch_arcgis(BIOSOLIDS)
    print(f"    {len(gdf):,} of {total:,} expected")
    if len(gdf) != total:
        print(f"    WARNING: count mismatch — expected {total:,}, got {len(gdf):,}")

    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"ohio_biosolids_{SNAPSHOT}.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection",
                                "features": json.loads(gdf.to_json())["features"]}),
                    encoding="utf-8")
    print(f"    saved {path}")
    return gdf


def reference_layers():
    """Subwatersheds and drinking water protection areas."""
    print("HUC-12 subwatersheds")
    huc12 = fetch_arcgis(WBD_HU12, geometry=OHIO_BBOX,
                         geometryType="esriGeometryEnvelope", inSR=4326,
                         spatialRel="esriSpatialRelIntersects",
                         maxAllowableOffset=0.0005, page_size=200)
    print(f"    {len(huc12):,}")

    print("Source water protection areas")
    parts = []
    for lid, label in SWAP_LAYERS.items():
        g = fetch_arcgis(f"{SWAP}/{lid}/query", page_size=500)
        g["layer"] = label
        parts.append(g)
    swap = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True),
                            geometry="geometry", crs="EPSG:4326")
    print(f"    {len(swap):,}")
    return huc12, swap


# --------------------------------------------------------------------------- #
# transform
# --------------------------------------------------------------------------- #
def assign_watersheds(active, huc12):
    """Acreage per subwatershed, with the basin taken from the HUC code itself."""
    fields = active.to_crs(EQUAL_AREA)
    huc = huc12.to_crs(EQUAL_AREA)
    huc["watershed_acres"] = huc.geometry.area / ACRES_PER_SQM

    cent = fields[["facility", "county", "acres", "geometry"]].copy()
    cent["geometry"] = cent.geometry.centroid

    joined = gpd.sjoin(cent, huc[["huc12", "name", "watershed_acres", "geometry"]],
                       how="left", predicate="within")
    joined = joined[~joined.index.duplicated(keep="first")]
    print(f"    {joined['huc12'].notna().sum():,} assigned, "
          f"{joined['huc12'].isna().sum()} unmatched")

    out = (joined.dropna(subset=["huc12"])
           .groupby(["huc12", "name", "watershed_acres"], as_index=False)
           .agg(applied_acres=("acres", "sum"),
                n_fields=("acres", "size"),
                n_facilities=("facility", "nunique")))
    out["pct_of_watershed"] = 100 * out["applied_acres"] / out["watershed_acres"]
    out["basin"] = out["huc12"].str[:2].map({"04": "Lake Erie", "05": "Ohio River"})
    out["wleb"] = out["huc12"].str[:4].eq("0410")      # Western Lake Erie Basin
    out["snapshot_date"] = SNAPSHOT
    return out


def intersect_protection_areas(active, swap):
    """Which fields overlap a drinking water protection area, and whose."""
    swap_p = swap.to_crs(EQUAL_AREA).copy()
    swap_p["area_type"] = swap_p["area_type"].fillna("Groundwater Protection Area")
    swap_p["tier"] = swap_p["area_type"].map(
        lambda a: "Tier 1" if a in TIER1 else ("Tier 2" if a in TIER2 else "Excluded"))
    zones = swap_p[swap_p.tier != "Excluded"]

    fields = active.to_crs(EQUAL_AREA)[["facility", "county", "acres", "geometry"]].copy()
    fields["field_id"] = fields.index

    # full polygons, not centroids: a 7-acre wellhead zone can overlap a 50-acre
    # field without containing its centre, and those are the cases that matter
    hits = gpd.sjoin(fields,
                     zones[["sys_name", "pwsid", "sys_type", "county",
                            "area_type", "tier", "geometry"]],
                     how="inner", predicate="intersects", lsuffix="f", rsuffix="z")
    hits = hits.drop(columns="geometry")
    hits["snapshot_date"] = SNAPSHOT

    t1 = hits[hits.tier == "Tier 1"].drop_duplicates("field_id")
    print(f"    Tier 1: {len(t1):,} fields, {t1.acres.sum():,.0f} acres")
    return hits


# --------------------------------------------------------------------------- #
# load
# --------------------------------------------------------------------------- #
def get_engine():
    load_dotenv(override=True)
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set — add it to .env or to CI secrets")
    engine = create_engine(url)
    with engine.begin() as con:
        con.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    return engine


def write(engine, df, name, mode="replace"):
    if isinstance(df, gpd.GeoDataFrame) and "geometry" in df.columns:
        df.to_postgis(name, engine, if_exists=mode, index=False)
    else:
        df.to_sql(name, engine, if_exists=mode, index=False)
    with engine.begin() as con:
        n = con.execute(text(f'SELECT count(*) FROM "{name}"')).scalar()
    print(f"    {name:<20} {n:>8,} rows  ({mode})")


def load_warehouse(engine, fields, watersheds, hits):
    write(engine, fields, "fields_current", "replace")
    write(engine, watersheds, "watershed_loading", "replace")
    write(engine, hits, "fields_in_swpa", "replace")

    # append-only history; deleting today's rows first keeps a re-run idempotent
    hist = fields.drop(columns="geometry").copy()
    hist["snapshot_date"] = SNAPSHOT
    with engine.begin() as con:
        if engine.dialect.has_table(con, "fields_history"):
            con.execute(text("DELETE FROM fields_history WHERE snapshot_date = :d"),
                        {"d": SNAPSHOT})
    write(engine, hist, "fields_history", "append")


# --------------------------------------------------------------------------- #
def main():
    print(f"=== Ohio biosolids pipeline — {SNAPSHOT} ===\n")

    gdf = extract_biosolids()
    active = gdf[gdf["retired"] == "No"].copy()
    print(f"    {len(active):,} active ({len(gdf) - len(active):,} retired)\n")

    huc12, swap = reference_layers()

    print("\nSubwatershed assignment")
    watersheds = assign_watersheds(active, huc12)

    print("Protection area overlap")
    hits = intersect_protection_areas(active, swap)

    print("\nLoading warehouse")
    fields = active.to_crs(4326).copy()
    fields["field_id"] = fields.index
    load_warehouse(get_engine(), fields, watersheds, hits)

    print("\nDone.")


if __name__ == "__main__":
    main()
