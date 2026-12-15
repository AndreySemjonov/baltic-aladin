"""ICESat-2's near-shore depths over a SWAN area (NASA's ATL24, "Along Track Coastal and Nearshore Bathymetry": the laser's
photons NASA classed as seabed, worldwide since 2018), to check and anchor survey.py's satellite depths (the owner,
22.11.2026, Puunsi's stony shoal read deep: "I would go with B and C", then "put secrets").

  python3 swan/icesat.py AREA [--out DIR] [--files]  ->  DIR/AREA-icesat.json: {"area", "via", "passes", "points":
      [[lat, lon, depth m below the sea surface the laser saw, "YYYY-MM-DD", beam, NASA's confidence 0-1,
       the seabed's height over the geoid (ortho_h), the moment (Unix s)], ...]}

From NASA's Harmony (it cuts the area out next to the data: a minute or two); --files, or if Harmony fails, from NSIDC's
files themselves (earthaccess over HTTPS, only the area's stretch of each track; 10-60 minutes an area). Both with the
owner's NASA Earthdata account (EARTHDATA_USERNAME / EARTHDATA_PASSWORD, baltic-aladin secrets). SlideRule before: since
v5.9 (25.11.2026) it answers no one without a GitHub login, its token with write access (15.12.2026).
Lazy imports: only these jobs install harmony-py, earthaccess and h5py.
"""
import json
import math
import sys
import time
from pathlib import Path

BEAMS = ("gt1l", "gt1r", "gt2l", "gt2r", "gt3l", "gt3r")
BATHY = 40  # class_ph: seabed (41 the sea surface)
# ATL24 in NASA's catalogue, versions 3 and 2: a pass from the newest that has it (10 of Kailua's 21 passes with points not
# in 3 yet, 15.12.2026; those in both the same point for point).
ATL24 = "C4312123631-NSIDC_CPRD", "C4085168939-NSIDC_CPRD"
EPOCH = 1514764800  # delta_time's zero, 2018-01-01, in Unix s


def area_bbox(name):
    """The area's (west, south, east, north) from the store's index."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tables as T

    a = next((x for x in (T._json(T.STORE + "index.json") or {}).get("areas", []) if x["area"] == name), None)
    if a is None:
        raise SystemExit(f"{name}: not in the index")
    x, y, w, h = a["box"]
    lat = lambda my: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * my))))  # noqa: E731
    return x * 360 - 180, lat(y + h), (x + w) * 360 - 180, lat(y)


def _span(ds, lo, hi):
    """A track's photons with lo <= lat <= hi as indices [i0, i1): lat runs one way along a track here (the orbit turns
    only at ~92 N/S), so a binary search reads ~2 x 25 single values, not the whole track (the first run read every
    beam's whole lat and lon: ~70 passes took over 40 min; the owner, 22.11.2026: "make it faster for next areas")."""
    n = ds.shape[0]
    if n == 0:
        return 0, 0
    up = float(ds[n - 1]) >= float(ds[0])

    def first(pred):
        L, R = 0, n
        while L < R:
            m = (L + R) // 2
            if pred(float(ds[m])):
                R = m
            else:
                L = m + 1
        return L

    if up:
        return first(lambda v: v >= lo), first(lambda v: v > hi)
    return first(lambda v: v <= hi), first(lambda v: v < lo)


_LOGGED = []


def _pass(job):
    """One pass's seabed points in the box: [[lat, lon, depth, day, beam], ...]; its time printed."""
    import earthaccess
    import h5py

    url, title, (W, S, E, N) = job
    if not _LOGGED:
        earthaccess.login(strategy="environment")
        _LOGGED.append(True)
    day, t0, pts, note = f"{title[6:10]}-{title[10:12]}-{title[12:14]}", time.time(), [], ""
    try:
        # (Small blocks, kept: the default 5 MB read-ahead fetched megabytes for each single value the search reads.)
        fs = earthaccess.get_fsspec_https_session()
        with fs.open(url, block_size=256 * 1024, cache_type="blockcache") as f, h5py.File(f, "r") as h:
            pts = _read(h, (W, S, E, N), day)
    except Exception as error:  # (a file that won't open: told, the rest go on)
        note = f", skipped: {error}"
    print(f"{title}: {len(pts)} points in {time.time() - t0:.0f} s{note}", flush=True)
    return pts


def _read(h, box, day):
    """An ATL24 file's seabed photons in the box, as points (the docstring's columns)."""
    (W, S, E, N), pts = box, []
    for b in BEAMS:
        if b not in h or "lat_ph" not in h[b]:
            continue
        g = h[b]
        i0, i1 = _span(g["lat_ph"], S, N)
        if i1 <= i0:
            continue
        la, lo, cls, oh, conf, t = (g[k][i0:i1] for k in ("lat_ph", "lon_ph", "class_ph", "ortho_h", "confidence", "delta_time"))
        d = g["surface_h"][i0:i1] - oh
        keep = (cls == BATHY) & (lo >= W) & (lo <= E) & (d == d)
        pts += [[round(float(y), 6), round(float(x), 6), round(float(z), 2), day, b, round(float(c), 2), round(float(o), 2),
                 int(EPOCH + q)] for y, x, z, c, o, q in zip(la[keep], lo[keep], d[keep], conf[keep], oh[keep], t[keep])]
    return pts


def by_harmony(box):
    """The box's seabed photons from NASA's Harmony (it cuts each pass's file to the box on NASA's side; the owner's
    Earthdata login, as the files')."""
    import os
    import re
    import tempfile

    import h5py
    from harmony import BBox, Client, Collection, Request

    client = Client(auth=(os.environ["EARTHDATA_USERNAME"], os.environ["EARTHDATA_PASSWORD"]))
    pts, seen = [], set()
    for version in ATL24:
        try:
            job = client.submit(Request(collection=Collection(id=version), spatial=BBox(*box), skip_preview=True))
        except Exception as error:
            if "no matching granules" in str(error).lower():  # (no pass over the box in this version)
                continue
            raise
        client.wait_for_processing(job)
        with tempfile.TemporaryDirectory() as tmp:
            got = {re.search(r"ATL24_(\d{14}_\d{8})", f)[1]: f for f in (f.result() for f in client.download_all(job, directory=tmp))}
            for key in sorted(got.keys() - seen):
                with h5py.File(got[key], "r") as h:
                    pts += _read(h, box, f"{key[:4]}-{key[4:6]}-{key[6:8]}")
        seen |= got.keys()
    print(f"harmony: {len(seen)} passes, {len(pts)} seabed points", flush=True)
    return pts


def points(name, out, files=False):
    box, t0 = area_bbox(name), time.time()
    if not files:
        try:
            pts = by_harmony(box)
            print(name, f"in {time.time() - t0:.0f} s", flush=True)
            _write(name, out, box, pts, "harmony", len({(p[3], p[4]) for p in pts}))
            return
        except Exception as error:  # (Harmony down or changed: the slow way still works)
            print(name, f"Harmony failed ({error}), reading the files instead", flush=True)
    _by_files(name, out, box)


def _write(name, out, box, pts, via, passes):
    res = {"area": name, "bbox": list(box), "via": via, "passes": passes, "points": pts,
           "made": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())}
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / f"{name}-icesat.json").write_text(json.dumps(res))


def _by_files(name, out, box):
    import earthaccess
    from concurrent.futures import ProcessPoolExecutor

    W, S, E, N = box
    earthaccess.login(strategy="environment")
    found = earthaccess.search_data(short_name="ATL24", bounding_box=(W, S, E, N))
    # (The newest version of each pass: the catalogue lists every version's file.)
    newest = {}
    for g in found:
        title = g["umm"]["GranuleUR"]
        # (ATL24_<time>_<track,cycle,segment>_<ATL03 release>_<ATL03 version>_<ATL24 version>_<revision>)
        part = title.split("_")
        key, ver = part[1] + part[2], part[5]
        if key not in newest or ver > newest[key][0]:
            newest[key] = (ver, g)
    grans = [g for _, g in newest.values()]
    print(name, f"{len(found)} files listed, {len(grans)} passes", flush=True)
    jobs = []
    for g in grans:
        links = [u for u in g.data_links(access="external") if u.endswith(".h5")]
        if links:
            jobs.append((links[0], g["umm"]["GranuleUR"], (W, S, E, N)))
    # (Four passes at a time, one a core: h5py holds one lock in a process.)
    t0, pts, used = time.time(), [], 0
    with ProcessPoolExecutor(4) as ex:
        for p in ex.map(_pass, jobs):
            pts += p
            used += bool(p)
    print(name, f"{len(jobs)} passes read in {time.time() - t0:.0f} s", flush=True)
    _write(name, out, box, pts, "files", used)
    print(name, f"{len(pts)} seabed points from {used} passes", flush=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    points(args[0], args[args.index("--out") + 1] if "--out" in args else "icesat",
           "--files" in args)
