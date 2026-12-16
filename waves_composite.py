"""Europe's fine waves as one tile set (the app's docs/WAVES_PLAN.md, W2; the owner, 14.10.2026):
the Copernicus Marine regional wave models and DWD's EWAM blended into tiles/waves, at each place
the finest model that reaches it, fading into the next over its area's edge (as the Mix's models):

1. Baltic (BAL WAV, WAM, 1 nautical mile)
2. North-West Shelf (NWS WAV, about 1.5 km): the North Sea, the Channel, the UK and Ireland
3. Iberia-Biscay-Ireland (IBI WAV, about 3 km): Portugal, Spain's Atlantic, Biscay
4. Black Sea (BS WAV, about 2.5 km)
5. Mediterranean (MED WAV, about 4.6 km)
6. EWAM (DWD, about 5 km, 78 hours) under them all

Hourly for 2 days, every 3 hours to 6 days and every 6 to 10, as far as each model goes; zooms
3-7. The app draws the world's waves (tiles/waves-world) under it and after it. The height,
the period (peak) and the direction it comes from, as waves_tiles.py; the weight as alpha.
Each hour's swell too, blended the same way, as the frame's "swell" pack (waves_tiles.swell_hour's format: the main
swell m, its period, the wind waves m; the Copernicus models' VHM0_SW1, VTM01_SW1 the swell part's mean period, VHM0_WW,
EWAM's SHTS, PPTS its peak, SHWW): the wave map's Swell view, as fine as the heights (the owner, 17.11.2026: "swell map
not full and low resolution", EWAM's 5 km alone before); tiles/swell-world under it.
The hours are made in 4 processes, each reading its own hours of each model.

Free data, but Copernicus needs our account (COPERNICUSMARINE_SERVICE_USERNAME and _PASSWORD,
GitHub secrets). Source: E.U. Copernicus Marine Service Information; DWD EWAM (CC BY 4.0).

    python waves_composite.py [--local DIR] [--hours N]
"""
import multiprocessing
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np

import quality
import tiler
import wave_map
import waves_tiles
import world_tiles
from waves_tiles import direction_parts, filled, regular_grid

# Finest first (BAL before NWS in the Kattegat: the Baltic's own model, as the Baltic picture).
MODELS = [
    ("BAL", "cmems_mod_bal_wav_anfc_PT1H-i"),
    ("NWS", "cmems_mod_nws_wav_anfc_1.5km_PT1H-i"),
    ("IBI", "cmems_mod_ibi_wav_anfc_0.027deg_PT1H-i"),
    ("BS", "cmems_mod_blk_wav_anfc_2.5km_PT1H-i"),
    ("MED", "cmems_mod_med_wav_anfc_4.2km_PT1H-i"),
]
VARIABLES = ("VHM0", "VTPK", "VMDR")  # VTPK: the peak period (the owner, 16.11.2026), not the mean VTM10
SWELL = ("VHM0_SW1", "VTM01_SW1", "VHM0_WW")
# The swell's way and the wind waves' period and way (the owner, 17.11.2026: "Add swell and wind waves as two systems"):
# each hour's "swelldir" (the swell's height, period, way) and "windsea" (the wind waves') packs in the waves' format, the
# web map's crests drawing the two crossing.
SEAS = ("VMDR_SW1", "VTM01_WW", "VMDR_WW")
ZOOMS = range(3, 8)
FADE_KM = 40
STEPS = list(range(0, 48)) + list(range(48, 145, 3)) + list(range(150, 241, 6))
# Hours a process reads at once: 6 until the seas' three variables (17.11.2026) kept the memory as it was; 2 since
# 01.12.2026 (the owner: "Yes, A and B"): at 4 the worker reached 23-25 GB and the kernel killed it on a full Tower.
BLOCK = 2
# The toolbox's chunk_size_limit: 0 reads only the hours asked for. Its default groups 200 hours into one read: 2 hours
# took 10.7 GB and 777 MB down instead of 0.3 GB and 18 MB, the same values (16.12.2026; a run 33 GB and 2 h).
CHUNKS = 0
CREDIT = "E.U. Copernicus Marine Service Information (BAL, NWS, IBI, BS, MED wave forecasts); Deutscher Wetterdienst (DWD), EWAM (CC BY 4.0)"


class Grid:
    """One model's hour: its fields (land filled 3 cells out), where it lies and how much it counts."""

    def __init__(self, name, box, place, sample, height, period, direction, swell=None, seas=None):
        self.name, self.box, self.place, self.sample = name, box, place, sample
        self.height, self.period = height, period
        self.east, self.north = direction_parts(direction)
        self.swell = swell  # (swell m, its period s, wind waves m), land filled as the rest; None: not read
        # (the swell's way east and north parts, the wind waves' period, their way's parts), filled as the rest; None: not read
        self.seas = seas

    def touches(self, lon, lat):
        south, north, west, east = self.box
        return lat.max() >= south and lat.min() <= north and lon.max() >= west and lon.min() <= east

    def at(self, lon, lat):
        """Height, period, direction parts and weight at the pixels (weight 0 where it has none)."""
        col, row, inside = self.place(lon, lat)
        weight = inside * tiler.edge_weight(lon, lat, self.box, FADE_KM)
        if not np.any(weight > 0):
            return None
        h = self.sample(self.height, col, row)
        weight = np.where(np.isfinite(h) & (weight > 0), weight, 0).astype(np.float32)
        if not np.any(weight > 0):
            return None
        parts = [self.sample(v, col, row) for v in self.swell] if self.swell else [np.zeros_like(h)] * 3
        seas = [self.sample(v, col, row) for v in self.seas] if self.seas else [np.zeros_like(h)] * 5
        # The ways' parts by their part's height, so a part with none doesn't turn the blend.
        swell_m, chop_m = np.nan_to_num(parts[0]), np.nan_to_num(parts[2])
        seas = [seas[0] * swell_m, seas[1] * swell_m, seas[2], seas[3] * chop_m, seas[4] * chop_m]
        return (np.nan_to_num(h), np.nan_to_num(self.sample(self.period, col, row)),
                np.nan_to_num(self.sample(self.east, col, row)), np.nan_to_num(self.sample(self.north, col, row)),
                *(np.nan_to_num(v) for v in parts), *(np.nan_to_num(v) for v in seas), weight)


def swell_parts(swell, period, chop, missing):
    """The swell parts filled as the rest: blank at sea where there is none, so 0 there first."""
    return tuple(filled(np.where(missing, np.nan, np.nan_to_num(v)), missing) for v in (swell, period, chop))


def seas_parts(swell_way, chop_period, chop_way, missing):
    """The swell's way, the wind waves' period and way as (east, north, period, east, north), filled as the rest."""
    se, sn = direction_parts(np.nan_to_num(swell_way))
    ce, cn = direction_parts(np.nan_to_num(chop_way))
    return tuple(filled(np.where(missing, np.nan, v), missing) for v in (se, sn, np.nan_to_num(chop_period), ce, cn))


def cmems_grid(name, ds, index):
    """A Copernicus model's hour `index` of `ds` (loaded) as a Grid."""
    lats, lons = ds["latitude"].values.astype(np.float64), ds["longitude"].values.astype(np.float64)
    fields = {v: ds[v].values[index].astype(np.float32) for v in VARIABLES + SWELL + SEAS if v in ds}
    missing = ~np.isfinite(fields["VHM0"])
    place, sample = regular_grid(lats[0], lons[0], lats[1] - lats[0], lons[1] - lons[0], len(lats), len(lons), False)
    box = (float(lats.min()), float(lats.max()), float(lons.min()), float(lons.max()))
    h, p, d = (filled(fields[v], missing) for v in VARIABLES)
    swell = swell_parts(*(fields[v] for v in SWELL), missing) if all(v in fields for v in SWELL) else None
    seas = seas_parts(*(fields[v] for v in SEAS), missing) if all(v in fields for v in SEAS) else None
    return (Grid(name, box, place, sample, h, p, d, swell, seas), np.where(missing, np.nan, fields["VHM0"]),
            np.where(missing, np.nan, fields["VTPK"]))


def ewam_grid(run, step):
    """EWAM's hour as a Grid (None when it can't be read)."""
    messages = {}
    for variable in wave_map.VARIABLES:
        try:
            messages[variable] = wave_map.download(run, step, variable)
        except Exception as error:
            print(f"EWAM {variable} +{step} h: {error}", flush=True)
            return None
    # The swell's and the wind waves' ways (optional: without them the hour has no seas).
    for variable in ("MDTS", "MDWW"):
        try:
            messages[variable] = wave_map.download(run, step, variable)
        except Exception as error:
            print(f"EWAM {variable} +{step} h: {error}", flush=True)
    fields, missing, grid = waves_tiles.ewam_decode(messages)
    lat0, lon0 = grid["latitudeOfFirstGridPointInDegrees"], grid["longitudeOfFirstGridPointInDegrees"]
    lon0 = lon0 - 360 if lon0 > 180 else lon0
    dlat = grid["jDirectionIncrementInDegrees"] * (1 if grid["jScansPositively"] else -1)
    dlon, nj, ni = grid["iDirectionIncrementInDegrees"], grid["Nj"], grid["Ni"]
    place, sample = regular_grid(lat0, lon0, dlat, dlon, nj, ni, False)
    box = (min(lat0, lat0 + dlat * (nj - 1)), max(lat0, lat0 + dlat * (nj - 1)), lon0, lon0 + dlon * (ni - 1))
    h, p, d = (filled(fields[name], missing) for name in ("SWH", "PERIOD", "MWD"))
    swell = swell_parts(*(fields[name] for name in ("SHTS", "PPTS", "SHWW")), missing)
    seas = seas_parts(fields["MDTS"], fields["PPWW"], fields["MDWW"], missing) if "MDTS" in fields and "MDWW" in fields else None
    return Grid("EWAM", box, place, sample, h, p, d, swell, seas), np.where(missing, np.nan, fields["SWH"]), np.where(missing, np.nan, fields["PERIOD"])


def composite(grids, keys):
    """The hour's packs (the waves, the swell, the swell's and the wind waves' own): each tile blended from the grids in
    order (each over the ones after it by its weight); tiles with nothing left out."""
    tiles, swells, swellways, windseas = {}, {}, {}, {}
    for key in keys:
        lon, lat = tiler.tile_lonlat(*key)
        shape = lon.shape
        acc = [np.zeros(shape, np.float32) for _ in range(12)]
        remaining = np.ones(shape, np.float32)
        for grid in grids:
            if not grid.touches(lon, lat):
                continue
            got = grid.at(lon, lat)
            if got is None:
                continue
            *values, weight = got
            share = weight * remaining
            for i, value in enumerate(values):
                acc[i] += share * value
            remaining *= 1 - weight
            if not np.any(remaining > 0.002):
                break
        total = 1 - remaining
        if not np.any(total > 0.004):
            continue
        safe = np.maximum(total, 1e-6)
        height = np.where(total > 0.004, acc[0] / safe, np.nan)
        direction = (np.degrees(np.arctan2(acc[2], acc[3])) + 360) % 360
        rgb = tiler.waves_rgb(height, acc[1] / safe, direction)
        alpha = np.where(total > 0.004, np.clip(np.rint(total * 255), 1, 255), 0)
        tiles[key] = world_tiles.png(np.concatenate([rgb, alpha[..., None]], axis=-1).astype(np.uint8), "RGBA")
        # The swell pack (waves_tiles.swell_hour): red the swell m x 20 + 1, green its period s x 10, blue the wind waves.
        swell, chop = (np.where(total > 0.004, acc[i] / safe, np.nan) for i in (4, 6))
        metres = [np.where(np.isfinite(v), np.clip(np.rint(np.nan_to_num(v) * 20) + 1, 1, 255), 0) for v in (swell, chop)]
        swells[key] = world_tiles.png(np.stack([metres[0], np.clip(np.rint(acc[5] / safe * 10), 0, 255), metres[1], alpha],
                                               axis=-1).astype(np.uint8), "RGBA")
        # Each part in the waves' format (its height, period, way), for the web map's two crest systems.
        for out_tiles, h_part, period, east, north in ((swellways, swell, acc[5] / safe, acc[7], acc[8]),
                                                       (windseas, chop, acc[9] / safe, acc[10], acc[11])):
            way = (np.degrees(np.arctan2(east, north)) + 360) % 360
            part = tiler.waves_rgb(h_part, period, way)
            out_tiles[key] = world_tiles.png(np.concatenate([part, alpha[..., None]], axis=-1).astype(np.uint8), "RGBA")
    sizes = {z: tiler.SIZE for z in ZOOMS}
    return (world_tiles.encode(tiles, sizes), world_tiles.encode(swells, sizes), world_tiles.encode(swellways, sizes),
            world_tiles.encode(windseas, sizes))


def make_block(job):
    """Some hours (Unix times) in one process: (time, pack or None, [(model, reason)]) each."""
    times, keys, have, ewam_run = job
    import copernicusmarine
    loaded = {}
    for name, dataset in MODELS:
        wanted = [t for t in times if t in have.get(name, ())]
        if not wanted:
            continue
        try:
            ds = copernicusmarine.open_dataset(dataset_id=dataset, variables=list(VARIABLES + SWELL + SEAS), service="arco-geo-series", chunk_size_limit=CHUNKS)
            stamps = ds["time"].values.astype("datetime64[s]").astype(np.int64)
            index = [int(np.nonzero(stamps == t)[0][0]) for t in wanted]
            began = time.time()
            loaded[name] = (ds.isel(time=index).load(), wanted)
            print(f"{name}: {len(wanted)} hours read in {time.time() - began:.0f} s", flush=True)
        except Exception as error:
            print(f"{name}: hours {wanted[0]}-{wanted[-1]} not read ({error})", flush=True)
    out = []
    ewam_time = int(datetime.strptime(ewam_run, "%Y%m%d%H").replace(tzinfo=timezone.utc).timestamp()) if ewam_run else None
    for t in times:
        grids, failures = [], []
        for name, _ in MODELS:
            if name not in loaded or t not in loaded[name][1]:
                continue
            ds, wanted = loaded[name]
            grid, height, period = cmems_grid(name, ds, wanted.index(t))
            # Copernicus lists a new run's hours before it fills them: an hour where every model was still empty made an
            # empty pack, refused by the server (413) after two hours' work, twice on 16.12.2026.
            if not np.isfinite(height).any():
                continue
            reason = quality.waves(height, period)
            if reason:
                failures.append((name, reason))
                continue
            grids.append(grid)
        if ewam_time is not None and (t - ewam_time) // 3600 in waves_tiles.EWAM_STEPS and (t - ewam_time) % 3600 == 0:
            got = ewam_grid(ewam_run, (t - ewam_time) // 3600)
            if got:
                grid, height, period = got
                reason = quality.waves(height, period)
                if reason:
                    failures.append(("EWAM", reason))
                else:
                    grids.append(grid)
        out.append((t, composite(grids, keys) if grids else (None, None, None, None), [g.name for g in grids], failures))
        print(f"  {datetime.fromtimestamp(t, timezone.utc):%d.%m %H} UTC: {', '.join(g.name for g in grids) or 'nothing'}", flush=True)
    return out


def sea_tiles(have, first):
    """The tiles at zooms 3-7 with sea in any model (from each one's first hour)."""
    import copernicusmarine
    grids = []
    for name, dataset in MODELS:
        if name not in have:
            continue
        ds = copernicusmarine.open_dataset(dataset_id=dataset, variables=list(VARIABLES), service="arco-geo-series", chunk_size_limit=CHUNKS)
        stamps = ds["time"].values.astype("datetime64[s]").astype(np.int64)
        t = min(have[name])
        began = time.time()
        grids.append(cmems_grid(name, ds.isel(time=[int(np.nonzero(stamps == t)[0][0])]).load(), 0)[0])
        print(f"{name}: first hour read in {time.time() - began:.0f} s", flush=True)
    if first:
        grids.append(first)
    keys = set()
    for grid in grids:
        for key in tiler.tiles_in_box(grid.box, ZOOMS):
            if key in keys:
                continue
            lon, lat = tiler.tile_lonlat(*key)
            if grid.at(lon, lat) is not None:
                keys.add(key)
    return sorted(keys)


def main():
    args = sys.argv[1:]
    local = args[args.index("--local") + 1] if "--local" in args else None
    limit = int(args[args.index("--hours") + 1]) if "--hours" in args else None
    # Worker processes (3: GitHub's; the home runner 1: three together peaked at 10.5 GB and were killed out of
    # memory beside WRF, 22.10.2026; one is ~4 GB and slower).
    workers = int(args[args.index("--workers") + 1]) if "--workers" in args else 3
    import copernicusmarine
    started = time.time()
    run_time = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    targets = [int((run_time + timedelta(hours=s)).timestamp()) for s in (STEPS[:limit] if limit else STEPS)]
    # Which of the hours each model has (its times only: no values read here).
    have = {}
    for name, dataset in MODELS:
        try:
            ds = copernicusmarine.open_dataset(dataset_id=dataset, variables=["VHM0"], service="arco-geo-series", chunk_size_limit=CHUNKS)
            stamps = set(int(s) for s in ds["time"].values.astype("datetime64[s]").astype(np.int64))
            have[name] = [t for t in targets if t in stamps]
            print(f"{name}: {len(have[name])} of {len(targets)} hours", flush=True)
        except Exception as error:
            print(f"{name}: not read ({error})", flush=True)
    try:
        ewam_run = wave_map.newest_run()
    except SystemExit as error:
        print(f"EWAM: {error}", flush=True)
        ewam_run = None
    first = None
    if ewam_run:
        ewam_time = datetime.strptime(ewam_run, "%Y%m%d%H").replace(tzinfo=timezone.utc)
        step = max(0, int((run_time - ewam_time).total_seconds() // 3600))
        got = ewam_grid(ewam_run, step) if step in waves_tiles.EWAM_STEPS else None
        first = got[0] if got else None
    if not have and not first:
        raise SystemExit("no wave model could be read")
    keys = sea_tiles(have, first)
    print(f"{len(keys)} tiles with sea, {time.time() - started:.0f} s", flush=True)
    out = tiler.Run("waves", run_time, ZOOMS, "Copernicus seas, EWAM", CREDIT, True, local)
    blocks = [targets[i:i + BLOCK] for i in range(0, len(targets), BLOCK)]
    jobs = [(block, keys, {n: set(h) for n, h in have.items()}, ewam_run) for block in blocks]
    # Fresh processes (spawned): forked after the Copernicus toolbox's threads they hung.
    with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        for results in pool.map(make_block, jobs):
            for t, (data, swell, swellway, windsea), models, failures in results:
                for name, reason in failures:
                    out.report.fail(name, t, reason)
                out.report.count()
                if data is None:
                    continue
                out.put(t, data)
                out.put(t, swell, kind="swell")
                out.put(t, swellway, kind="swelldir")
                out.put(t, windsea, kind="windsea")
            print(f"  {len(out.frames)} hours, {out.bytes / 1e6:.0f} MB, {time.time() - started:.0f} s", flush=True)
    if not out.frames:
        raise SystemExit("no hours made")
    out.finish()


if __name__ == "__main__":
    main()
