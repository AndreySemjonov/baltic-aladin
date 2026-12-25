"""The jobs' own rules, no network (python test_jobs.py): GFS's hour out of its means, a published index or a spot list that
can't be read stops the job, the ops panel's Access token."""
import base64
import hashlib
import io
import json
import sys
import tempfile
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "runner" / "ops"))
sys.path.insert(0, str(Path(__file__).parent / "wrf_poc"))
import access  # noqa: E402
import mac_beat  # noqa: E402
import mix_tiles  # noqa: E402
import spot_points  # noqa: E402
import world_tiles  # noqa: E402

# GFS: hours of rain, their means since the last 6-hour mark, the hours back; 3-hourly past 120 h.
rain = [0, 1, 3, 0, 2, 0, 6, 5, 0]
before = None
for step in range(1, len(rain)):
    start = (step - 1) // 6 * 6
    mean = sum(rain[start + 1:step + 1]) / (step - start)
    assert abs(world_tiles.gfs_rate(mean, step, before) - rain[step]) < 1e-9, step
    before = (step, mean)
assert world_tiles.gfs_rate(2.0, 123, (120, 9.0)) == 2.0 and world_tiles.gfs_rate(3.0, 126, (123, 2.0)) == 4.0


def raises(call, kind):
    try:
        call()
    except kind:
        return True
    return False


def answers(code):
    def opened(request, timeout=0):
        raise urllib.error.HTTPError("u", code, "", {}, io.BytesIO())
    return opened


world_tiles.time.sleep = lambda s: None
opener = world_tiles.urllib.request.urlopen
world_tiles.urllib.request.urlopen = answers(404)
assert world_tiles.published_index("x") is None and world_tiles.published("x") is None
world_tiles.urllib.request.urlopen = answers(503)
assert raises(lambda: world_tiles.published_index("x"), urllib.error.HTTPError)
assert raises(spot_points.spots, urllib.error.HTTPError) and raises(lambda: mix_tiles.catalog_points(250), Exception)
world_tiles.urllib.request.urlopen = opener

# Access: a token signed here with a key of our own (two Mersenne primes) among the team's.
P, Q, E = 2 ** 607 - 1, 2 ** 1279 - 1, 65537
N, D = P * Q, pow(E, -1, (P - 1) * (Q - 1))
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
number = lambda v: b64(v.to_bytes((v.bit_length() + 7) // 8, "big"))  # noqa: E731
access._certs.update(keys=[{"kid": "a", "n": number(N), "e": number(E)}], at=time.time())


def sign(text):
    size = (N.bit_length() + 7) // 8
    end = b"\0" + access.SHA256 + hashlib.sha256(text.encode()).digest()
    return pow(int.from_bytes(b"\0\1" + b"\xff" * (size - 2 - len(end)) + end, "big"), D, N).to_bytes(size, "big")


def token(alg="RS256", **changes):
    body = {"aud": [access.AUDIENCE], "iss": access.TEAM, "exp": time.time() + 60, **changes}
    text = b64(json.dumps({"alg": alg, "kid": "a"}).encode()) + "." + b64(json.dumps(body).encode())
    return text + "." + b64(sign(text))


good = token()
assert access.valid(good)
head, body, signature = good.split(".")
other = b64(json.dumps({"aud": [access.AUDIENCE], "iss": access.TEAM, "exp": time.time() + 9999}).encode())
for bad in (None, "", "x", "a.b.c", f"{head}.{other}.{signature}", f"{head}.{body}.", token(exp=time.time() - 1),
            token(aud=["another"]), token(iss="https://evil.cloudflareaccess.com"), token(alg="none")):
    assert not access.valid(bad), bad

# The Mac's beat: a run stopped by the pause isn't "going" any more.
with tempfile.TemporaryDirectory() as logs:
    mac_beat.wrf_state.LOCAL = f"{logs}/.state-{{region}}.json"
    Path(f"{logs}/.state-tarifa.json").write_text(json.dumps({"stage": "wps", "t": time.time(), "started": time.time()}))
    assert mac_beat.wrf_now("tarifa")["stage"] == "wps"
    Path(f"{logs}/PAUSED").touch()
    assert mac_beat.wrf_now("tarifa") is None
print("jobs: ok")
