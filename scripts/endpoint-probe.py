#!/usr/bin/env python3
"""Ask S3-compatible endpoints what they say to a signed request with the wrong region.

No credentials are used: the access key is the literal `probeaccesskey`, which
is what makes the test useful. Every provider validates the *shape* of the
signature and, for most of them, the region string, before it looks at the key.
So the answer tells you which failure you are about to hit in a real client:

  * a region/endpoint mismatch is reported before the key is ever checked;
  * a key that is not accepted is reported *after*, and looks nothing like it.

    python3 scripts/endpoint-probe.py                     # every target
    python3 scripts/endpoint-probe.py --target backblaze-b2

Standard library only, so it runs on the same python3 as everything else here.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import hmac
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

# 25 characters, `004` prefix: the shape of a Backblaze B2 key ID. A shorter key
# makes B2 answer `InvalidAccessKeyId: Malformed Access Key Id` before it looks
# at anything else, which would hide whether the region string was accepted.
ACCESS_KEY = "004deadbeefcafebabe000001"
SECRET_KEY = "probesecret"
ALGORITHM = "AWS4-HMAC-SHA256"

# name -> (endpoint, the region string that endpoint expects)
TARGETS = {
    "aws-s3": ("https://s3.eu-west-3.amazonaws.com", "eu-west-3"),
    "backblaze-b2": ("https://s3.us-west-004.backblazeb2.com", "us-west-004"),
    "wasabi": ("https://s3.eu-central-1.wasabisys.com", "eu-central-1"),
    "digitalocean-spaces": ("https://nyc3.digitaloceanspaces.com", "nyc3"),
    "ovhcloud": ("https://s3.gra.io.cloud.ovh.net", "gra"),
    "gcs-interop": ("https://storage.googleapis.com", "auto"),
}


def sign(method: str, url: str, region: str, service: str = "s3"):
    """Return the headers of a SigV4-signed request for an empty body."""
    u = urlparse(url)
    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(b"").hexdigest()
    host = u.netloc
    canonical_headers = (
        f"host:{host}\nx-amz-content-sha256:{payload_hash}\nx-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        [method, u.path or "/", u.query, canonical_headers, signed_headers, payload_hash]
    )
    scope = f"{datestamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            ALGORITHM,
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ]
    )

    def _h(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode(), hashlib.sha256).digest()

    k = _h(("AWS4" + SECRET_KEY).encode(), datestamp)
    k = _h(k, region)
    k = _h(k, service)
    k = _h(k, "aws4_request")
    signature = hmac.new(k, string_to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": (
            f"{ALGORITHM} Credential={ACCESS_KEY}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }


def call(url: str, region: str, timeout: int = 15):
    req = urllib.request.Request(url, method="GET", headers=sign("GET", url, region))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # DNS failure, timeout, TLS refusal
        return 0, f"{type(e).__name__}: {e}"


def parse(body: str):
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return "", body.strip()[:120].replace("\n", " ")
    code = root.findtext("Code") or ""
    msg = (root.findtext("Message") or "").strip()
    return code, msg[:140]


def probe(name: str, endpoint: str, region: str):
    rows = []
    for label, use_region in (
        ("as configured", region),
        ("wrong region", "us-east-1"),
        ("R2 style", "auto"),
    ):
        status, body = call(endpoint + "/", use_region)
        code, msg = parse(body)
        rows.append((label, use_region, status, code, msg))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", action="append", help="probe only these targets")
    ap.add_argument("--json", action="store_true", help="TSV-safe JSON output")
    args = ap.parse_args()

    names = args.target or list(TARGETS)
    print(f"{'target':22} {'case':14} {'region':12} {'http':4} code / message")
    for name in names:
        endpoint, region = TARGETS[name]
        for label, use_region, status, code, msg in probe(name, endpoint, region):
            print(
                f"{name:22} {label:14} {use_region:12} {status:<4} {code}: {msg}",
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
