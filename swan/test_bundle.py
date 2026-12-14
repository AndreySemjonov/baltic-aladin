"""tables.bundle: a level's runs into one pack and back (python swan/test_bundle.py)."""
import gzip, json, struct, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import tables

with tempfile.TemporaryDirectory() as d:
    home = Path(d)
    lvl = home / "out" / "lp0.6"
    lvl.mkdir(parents=True)
    want = {"w-045.0-6-2": b"wave" * 50, "c-090.0-10": b"chop" * 30}
    for n, b in want.items():
        (lvl / f"{n}.bin.gz").write_bytes(gzip.compress(b))
    (home / "out" / "reeds.bin.gz").write_bytes(gzip.compress(b"r"))
    p = tables.bundle(home, "lp0.6/")
    data = p.read_bytes()
    assert data[:4] == b"MGT1"
    n = struct.unpack("<I", data[4:8])[0]
    head = json.loads(data[8:8 + n])
    for name, b in want.items():
        o, l = head["tiles"][name]
        assert gzip.decompress(data[8 + n + o:8 + n + o + l]) == b
    assert not list(lvl.glob("*.bin.gz")) and (home / "out" / "reeds.bin.gz").exists()
    assert tables.bundle(home, "lp0.6/") == p  # made before: the pack kept
    assert tables.bundle(home, "") is None  # no runs at mean sea level here
print("bundle ok")
