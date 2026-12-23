"""Cloudflare Access's token checked, as the admin Worker does (tools/admin/access.js in the app's repo): signed by the
team's keys, for this panel, not expired. The header alone was enough till 24.12.2026 (audit 23.12.2026). The team and the
panel's audience tag are no secret: Access's sign-in address shows both. Plain Python: RS256 is one power and a compare."""
import base64
import hashlib
import hmac
import json
import time
import urllib.request

TEAM = "https://polished-butterfly-6af7.cloudflareaccess.com"
AUDIENCE = "f67d2c37212e448013b85af09f55d1947da26bfb39249bff60d6f644c7277e20"
# DigestInfo of SHA-256 (RFC 8017, 9.2).
SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")
_certs = {"keys": [], "at": 0}


def _bytes(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _key(kid):
    found = next((k for k in _certs["keys"] if k.get("kid") == kid), None)
    # Read again after an hour, or for a key not known (at most every 10 s); not readable: the keys had.
    if time.time() - _certs["at"] > (3600 if found else 10):
        _certs["at"] = time.time()
        try:
            request = urllib.request.Request(TEAM + "/cdn-cgi/access/certs", headers={"User-Agent": "MeteoGust ops panel"})
            with urllib.request.urlopen(request, timeout=10) as reply:
                _certs["keys"] = json.load(reply)["keys"]
        except (OSError, ValueError, KeyError) as error:
            print(f"Access's keys: {error}", flush=True)
        found = next((k for k in _certs["keys"] if k.get("kid") == kid), None)
    return found


def valid(token):
    try:
        head, body, signature = token.split(".")
        header, payload = json.loads(_bytes(head)), json.loads(_bytes(body))
        audience = payload["aud"] if isinstance(payload["aud"], list) else [payload["aud"]]
        if header["alg"] != "RS256" or payload["iss"] != TEAM or AUDIENCE not in audience or payload["exp"] <= time.time():
            return False
        key = _key(header["kid"])
        if not key:
            return False
        n, e, s = (int.from_bytes(_bytes(v), "big") for v in (key["n"], key["e"], signature))
        size = (n.bit_length() + 7) // 8
        end = b"\0" + SHA256 + hashlib.sha256(f"{head}.{body}".encode()).digest()
        return s < n and hmac.compare_digest(pow(s, e, n).to_bytes(size, "big"), b"\0\1" + b"\xff" * (size - 2 - len(end)) + end)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
