"""Our models' wind at the spots' points (the owner, 18.10.2026: step 2 of leaving Open-Meteo, the
spot page's wind from our own data): after each run of a model's tiles, its wind at every point a
spot reads it at (the app's catalog spots and the riders' public ones: each model's point, its
csPoints, and the spot itself for "Sea wind" off), every hour the tiles have, from its finest tiles'
nearest pixel; published as points/<set>.json through station-history, which puts it in the spots'
forecasts in place of Open-Meteo's wind for these models.

    {"set", "run", "updated", "times": [unix...], "points": {"<lat>,<lon>": [[east, north, gust] | null, ...]}}

m/s; the point's key its latitude and longitude to 4 decimals, no trailing zeros (as station-history
writes them). The hours before the run's first are kept from the file before (a day and a half), as
Open-Meteo's answers have the day before.

The weather too (step 3, the owner, 18.10.2026): the air, rain and clouds of the models whose weather
we make (ECMWF, ICON-EU, MET Nordic 1 km) at each spot ([air °C, rain mm an hour, cloud %, low, mid,
high %], points/<name>.json: ecmwf-wx, icon-eu-wx, metnordic-1km-wx), and the waves at each spot (EWAM
over Europe's seas, ECMWF's elsewhere: [height m, period s, direction °], the nearest sea pixel within
about 10 km: points/ewam.json, points/ecmwf-waves.json).

    python spot_points.py [set ...] [--force] [--local DIR]
"""
import io
import json
import math
import struct
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
from PIL import Image

import maplib
import packcache
import world_tiles

FILES = "https://files.meteogust.com/"
CATALOG = "https://data.meteogust.com/spots/catalog"
PUBLIC = "https://data.meteogust.com/spots/public"
# The app's Open-Meteo model keys and our sets of the same models (FMI's and ALADIN's come from
# their own files already).
SETS = {
    "dmi_harmonie_arome_europe": "dini", "metno_nordic": "metnordic-1km", "meteofrance_arome_france_hd": "arome",
    "knmi_harmonie_arome_netherlands": "harm-nl", "icon_d2": "icon-d2", "meteoswiss_icon_ch1": "icon-ch1",
    "italia_meteo_arpae_icon_2i": "icon-2i", "icon_eu": "icon-eu", "ecmwf_ifs": "ecmwf", "gfs_global": "gfs",
    "icon_global": "icon", "gem_global": "gdps",
}
KEEP_BEFORE = 36 * 3600
# The weather: its points file's name, its tiles' folder, the app's model key, the frames' packs.
WEATHER = {
    "ecmwf-wx": ("ecmwf", "ecmwf_ifs", ("temp", "rain", "cloud")),
    "icon-eu-wx": ("icon-eu-wx", "icon_eu", ("temp", "rain", "cloud")),
    "metnordic-1km-wx": ("metnordic-1km-wx", "metno_nordic", ("temp", "rain")),
    # The world's other models (world_tiles.py since 18.10.2026).
    "gfs-wx": ("gfs", "gfs_global", ("temp", "rain")),
    "icon-wx": ("icon", "icon_global", ("temp", "rain")),
    "gdps-wx": ("gdps", "gem_global", ("temp", "rain")),
}
WAVES = ("ewam", "ecmwf-waves", "waves-world")
# Waves: the nearest sea pixel within this many pixels at the set's finest zoom (EWAM's zoom 6 about
# 1.3 km a pixel in the Baltic: 8 pixels about 10 km; ECMWF's zoom 3 about 15 km: 1).
WAVE_SEARCH = {"ewam": 8, "ecmwf-waves": 1, "waves-world": 1}


def get(url, start=None, length=None, tries=4):
    # Our own packs from the home runner's disk when there (packcache); a whole one downloaded is kept there too.
    cached = packcache.read(url) if start is None else packcache.read_range(url, start, length)
    if cached is not None:
        return cached
    headers = {"User-Agent": maplib.USER_AGENT}
    if start is not None:
        headers["Range"] = f"bytes={start}-{start + length - 1}"
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as reply:
                data = reply.read()
            if start is None:
                packcache.store(url, data)
            return data
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            if attempt == tries - 1:
                raise
        except (urllib.error.URLError, OSError):
            if attempt == tries - 1:
                raise
        time.sleep(3 * (attempt + 1))


def key(lat, lon):
    """"57.0602,24.0207": 4 decimals, no trailing zeros (JavaScript's +x.toFixed(4)). A tie rounds away from zero as
    toFixed does, not to even as round(): Pāvilosta's ICON-EU point 56.90625 was "56.9062" here and "56.9063" on the
    server, so its wind was never found ("1 spot without our data for icon_eu" every 6 hours, 3.11.2026)."""
    def short(v):
        text = f"{Decimal(float(v)).quantize(Decimal('0.0001'), ROUND_HALF_UP):f}".rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text
    return short(lat) + "," + short(lon)


def spots():
    """The catalog's spots and the riders' public ones (their weights and points). A list that can't be read stops the
    job, tried again later: without the catalog 131 spots were 1, published as whole (audit 23.12.2026)."""
    out = []
    for url in (CATALOG, PUBLIC):
        for entry in json.loads(get(url))["spots"]:
            spot = entry.get("spot") or {}
            if isinstance(spot.get("weights"), dict) and spot.get("lat") is not None:
                out.append(spot)
    return out


def wanted(spots_list):
    """{set: {point key: (lat, lon)}}: each model's point at each spot, and the spot itself."""
    out = {}
    for spot in spots_list:
        lat, lon = float(spot["lat"]), float(spot["lon"])
        cs = spot.get("csPoints") or {}
        for model in spot["weights"]:
            if model not in SETS:
                continue
            places = out.setdefault(SETS[model], {})
            places[key(lat, lon)] = (lat, lon)
            point = cs.get(model)
            if isinstance(point, list) and len(point) == 2:
                places[key(*point)] = (float(point[0]), float(point[1]))
    return out


class PackReader:
    """A published pack's header and single tiles, by range requests."""

    def __init__(self, url, whole=False):
        self.url = url
        # `whole`: the caller reads most of its tiles (series_tiles: every tile of every hour): at home the pack is
        # fetched once whole into the cache, and every range after is read from the disk (not hundreds of requests).
        if whole and packcache.enabled() and packcache.read_range(url, 0, 8) is None:
            get(url)
        head = get(url, 0, 65536)
        if head is None or len(head) < 8:
            raise ValueError("no pack")
        n = struct.unpack("<I", head[4:8])[0]
        if 8 + n > len(head):
            head = get(url, 0, 8 + n)
        header = json.loads(head[8:8 + n])
        self.tiles, self.start = header["tiles"], 8 + n
        self.sizes = {int(z): s for z, s in header.get("sizes", {}).items()}

    def tile(self, z, x, y):
        at = self.tiles.get(f"{z}/{x}/{y}")
        if at is None:
            return None
        data = get(self.url, self.start + at[0], at[1])
        return np.asarray(Image.open(io.BytesIO(data)).convert("RGBA")) if data else None


def place(lat, lon, z, size):
    """The tile and its nearest pixel at zoom z."""
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    tx, ty = int(x), int(y)
    return tx, ty, min(int((x - tx) * size), size - 1), min(int((y - ty) * size), size - 1)


def wind(r, g, b, a):
    # Up to the model's faded edge (the owner, 21.10.2026: ICON-2I and ICON-CH2 empty at Leucate, at
    # their areas' edges; station-history's point series the same).
    return None if a < 8 else [round((r - 128) / 4, 2), round((g - 128) / 4, 2), round(b / 5, 2)]


def air(r, g, b, a):
    return None if a < 128 or r == 0 else [round((r - 1) / 3 - 40, 1)]


def rain(r, g, b, a):
    return None if a < 128 else [round((r / 50) ** 2, 2), round(g / 2.55)]


def clouds(r, g, b, a):
    return None if a < 128 else [round(r / 2.55), round(g / 2.55), round(b / 2.55)]


def waves(r, g, b, a):
    return None if a < 128 or r == 0 else [round((r - 1) / 20, 2), round(g / 10, 1), round(b * 360 / 256)]


def swell(r, g, b, a):
    """EWAM's swell pack (waves_tiles.swell_hour): [swell m, its peak period s, wind waves m]; the swell 0 m when
    there's none (red 1), the wind waves None when unknown."""
    return None if a < 128 or r == 0 else [round((r - 1) / 20, 2), round(g / 10, 1), round((b - 1) / 20, 2) if b else None]


def frame_values(url, points, zooms, sizes, decode=wind, search=0):
    """One hour's values (decode(r, g, b, a), or None) at each point: the finest zoom that has its
    tile; `search`: else the nearest pixel with a value within that many (the waves' sea)."""
    try:
        pack = PackReader(url)
    except Exception:
        return {k: None for k in points}
    out, tiles = {}, {}
    for k, (lat, lon) in points.items():
        out[k] = None
        for z in range(zooms[1], zooms[0] - 1, -1):
            size = pack.sizes.get(z) or sizes.get(z) or 256
            tx, ty, px, py = place(lat, lon, z, size)
            if f"{z}/{tx}/{ty}" not in pack.tiles:
                continue
            if (z, tx, ty) not in tiles:
                tiles[(z, tx, ty)] = pack.tile(z, tx, ty)
            pixels = tiles[(z, tx, ty)]
            if pixels is None or pixels.shape[0] != size:
                continue
            found = decode(*(int(c) for c in pixels[py, px]))
            for ring in range(1, search + 1):
                if found is not None:
                    break
                best = None
                for dy in range(-ring, ring + 1):
                    for dx in range(-ring, ring + 1):
                        if max(abs(dx), abs(dy)) != ring or not (0 <= py + dy < size and 0 <= px + dx < size):
                            continue
                        value = decode(*(int(c) for c in pixels[py + dy, px + dx]))
                        if value is not None and (best is None or dx * dx + dy * dy < best[0]):
                            best = (dx * dx + dy * dy, value)
                found = best[1] if best else None
            out[k] = found
            break
    return out


def weather_values(folder, frame, points, zooms, sizes, layers):
    """One hour's [air, rain, cloud, low, mid, high] at each point from its temp, rain and cloud packs."""
    parts = {}
    for layer, decode in (("temp", air), ("rain", rain), ("cloud", clouds)):
        if layer in layers and frame.get(layer):
            parts[layer] = frame_values(FILES + f"tiles/{folder}/{frame[layer]}", points, zooms, sizes, decode)
    out = {}
    for k in points:
        t, r, c = (parts.get(layer, {}).get(k) for layer in ("temp", "rain", "cloud"))
        if t is None and r is None:
            out[k] = None
            continue
        out[k] = [t[0] if t else None, r[0] if r else None, r[1] if r else None] + (c if c else [None, None, None])
    return out


def published(set_name):
    data = get(FILES + f"points/{set_name}.json?t={int(time.time())}")
    try:
        return json.loads(data) if data else None
    except ValueError:
        return None


# The sets whose index keeps the past day's hours from earlier runs for the map (the owner, 20.11.2026).
PAST_KEPT = ("metnordic-1km-wx", "metnordic-wx", "icon-eu-wx", "ecmwf")


def own_start(index, folder):
    """A PAST_KEPT set's own run's start (the points and series read only the run's own hours, as before), else 0:
    every hour."""
    if folder not in PAST_KEPT:
        return 0
    try:
        return datetime.strptime(index["run"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc).timestamp()
    except (KeyError, ValueError):
        return 0


def make(set_name, points, force=False, folder=None, values_of=None):
    """The set's points file, or None when the newest run's is published for these points; `folder`:
    its tiles' (when the file's name differs), `values_of(frame, zooms, sizes)`: an hour's values."""
    folder = folder or set_name
    index_data = get(FILES + f"tiles/{folder}/index.json?t={int(time.time())}")
    if not index_data:
        print(f"{set_name}: no index", flush=True)
        return None
    index = json.loads(index_data)
    run = index.get("runName")
    before = published(set_name)
    if not force and before and before.get("run") == run and set(points) <= set(before.get("points", {})):
        print(f"{set_name}: {run} published already", flush=True)
        return None
    # Never an older run over a newer one (19.10.2026, as spot_cells.py).
    import spot_cells
    mine, theirs = spot_cells.run_time(run), spot_cells.run_time(before.get("run")) if before else None
    if not force and mine and theirs and theirs > mine:
        print(f"{set_name}: {before.get('run')} is newer than {run}, kept", flush=True)
        return None
    frames = sorted((f for f in index["frames"] if f.get("file") and f["time"] >= own_start(index, folder)), key=lambda f: f["time"])
    zooms = index.get("zooms") or [0, 6]
    sizes = {int(z): s for z, s in (index.get("tileSizes") or {}).items()}
    started = time.time()
    values_of = values_of or (lambda f, zooms, sizes: frame_values(FILES + f"tiles/{folder}/{f['file']}", points, zooms, sizes))
    with ThreadPoolExecutor(16) as pool:
        values = list(pool.map(lambda f: values_of(f, zooms, sizes), frames))
    times = [f["time"] for f in frames]
    series = {k: [v[k] for v in values] for k in points}
    # The hours before this run's first, from the file before (the day before, as Open-Meteo's).
    if before and times:
        keep = [i for i, t in enumerate(before.get("times", [])) if times[0] - KEEP_BEFORE <= t < times[0]]
        if keep:
            old_times = [before["times"][i] for i in keep]
            for k in series:
                old = before.get("points", {}).get(k)
                series[k] = ([old[i] for i in keep] if old else [None] * len(keep)) + series[k]
            times = old_times + times
    found = sum(1 for k in series if any(v is not None for v in series[k]))
    print(f"{set_name} {run}: {len(points)} points ({found} with data), {len(times)} hours, {time.time() - started:.0f} s", flush=True)
    return {"set": set_name, "run": run, "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "times": times, "points": series}


def main():
    args = sys.argv[1:]
    local = Path(args[args.index("--local") + 1]) if "--local" in args else None
    chosen = [a for a in args if not a.startswith("--") and (local is None or a != str(local))]
    every = spots()
    by_set = wanted(every)
    force = "--force" in args or local is not None

    def publish(name, result):
        if result is None:
            return
        body = json.dumps(result, separators=(",", ":")).encode()
        if local:
            local.mkdir(parents=True, exist_ok=True)
            (local / f"{name}.json").write_bytes(body)
        else:
            print(world_tiles.upload(f"points/{name}.json", body).strip(), flush=True)

    # The wind and the weather come from the models' own cells since 18.10.2026 (spot_cells.py, in
    # each tile builder); from the tiles here only when asked by name (and the waves always).
    for set_name in sorted(set(SETS.values())):
        if set_name not in chosen:
            continue
        points = by_set.get(set_name)
        if points:
            publish(set_name, make(set_name, points, force))
    # The weather at the spots whose models it is; the waves at every spot.
    for name, (folder, model, layers) in WEATHER.items():
        if name not in chosen:
            continue
        points = {key(s["lat"], s["lon"]): (float(s["lat"]), float(s["lon"])) for s in every if model in s["weights"]}
        if points:
            publish(name, make(name, points, force, folder,
                               lambda f, zooms, sizes, points=points, folder=folder, layers=layers:
                               weather_values(folder, f, points, zooms, sizes, layers)))
    sea = {key(s["lat"], s["lon"]): (float(s["lat"]), float(s["lon"])) for s in every}
    for name in WAVES:
        if chosen and name not in chosen:
            continue
        publish(name, make(name, sea, force, None,
                           lambda f, zooms, sizes, name=name: frame_values(FILES + f"tiles/{name}/{f['file']}", sea, zooms, sizes,
                                                                          waves, WAVE_SEARCH[name])))
    # The swell and wind waves apart at every spot: the table's Swell rows (the owner, 17.11.2026: "add the swell row
    # to the table", then "Yes, world swell"): EWAM's (Europe's seas, its frames' "swell" pack) and Copernicus' global
    # one (swell_world.py, its frames' own pack); station-history takes EWAM's where it has the hour.
    # Each hour [swell m, period s, wind waves m, direction degrees]: the direction from the frame's "swelldir" pack (the
    # owner, 17.11.2026: "add swell direction to the swell rows"), left off where the run has none.
    def swell_values(f, zooms, sizes, folder, layer, search):
        if not f.get(layer):
            return {k: None for k in sea}
        out = frame_values(FILES + f"tiles/{folder}/{f[layer]}", sea, zooms, sizes, swell, search)
        if f.get("swelldir"):
            heading = frame_values(FILES + f"tiles/{folder}/{f['swelldir']}", sea, zooms, sizes, waves, search)
            for k, v in out.items():
                if v is not None:
                    v.append(heading[k][2] if heading.get(k) else None)
        return out

    for name, (folder, layer, search) in {"ewam-swell": ("ewam", "swell", 8), "swell-world": ("swell-world", "file", 1)}.items():
        if chosen and name not in chosen:
            continue
        publish(name, make(name, sea, force, folder,
                           lambda f, zooms, sizes, folder=folder, layer=layer, search=search:
                           swell_values(f, zooms, sizes, folder, layer, search)))


if __name__ == "__main__":
    main()
    # Out without the libraries' clean-up: their exit can crash Python after the work is published
    # ("double free or corruption", 18.10.2026), failing the run and the workflow's next step.
    sys.stdout.flush()
    sys.stderr.flush()
    import os
    os._exit(0)
