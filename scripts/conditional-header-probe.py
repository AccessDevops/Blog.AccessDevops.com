#!/usr/bin/env python3
"""Conditional and range headers, sent as raw signed HTTP to one endpoint.

    pip install boto3
    python3 scripts/conditional-header-probe.py http://127.0.0.1:18333 --label seaweedfs
    python3 scripts/conditional-header-probe.py http://127.0.0.1:15000 --label moto

boto3 refuses to send some of the combinations below (a multi-range `Range`
header, `If-Range`, `If-Match: *` on a GET), and the SDK raising a
`ParamValidationError` is not the provider answering. So the probe signs the
request itself with SigV4 and sends it with `requests`: every row is what the
server actually replied, headers included.

The object is 10 bytes, `0123456789`, ETag `"781e5e245d69b566979b86e28d23f2c7"`
(MD5 of the payload, no multipart, so the ETag is the MD5 here). A second
object is empty, because `Range: bytes=0-` on a zero-byte object is where
implementations disagree.

Rows are printed as TSV so two runs can be diffed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys

import boto3
import requests
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from botocore.config import Config

ACCESS = "AKIAIOSFODNN7EXAMPLE"
SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
REGION = "us-east-1"
BUCKET = "condprobe"
KEY = "ten.bin"
EMPTY_KEY = "empty.bin"
SPLICE_KEY = "splice.bin"
BODY = b"0123456789"


def client(endpoint: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=ACCESS,
        aws_secret_access_key=SECRET,
        region_name=REGION,
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 1}),
    )


def setup(endpoint: str) -> str:
    c = client(endpoint)
    try:
        c.create_bucket(Bucket=BUCKET)
    except Exception:
        pass
    c.put_object(Bucket=BUCKET, Key=KEY, Body=BODY)
    c.put_object(Bucket=BUCKET, Key=EMPTY_KEY, Body=b"")
    return c.head_object(Bucket=BUCKET, Key=KEY)["ETag"]


def send(endpoint: str, method: str, key: str, headers: dict[str, str], keep_body: bool = False) -> dict:
    url = f"{endpoint}/{BUCKET}/{key}"
    req = AWSRequest(method=method, url=url, headers=headers)
    SigV4Auth(Credentials(ACCESS, SECRET), "s3", REGION).add_auth(req)
    prepared = requests.Request(
        method=method, url=url, headers=dict(req.headers), data=b""
    ).prepare()
    try:
        r = requests.Session().send(prepared, timeout=20, stream=False)
    except Exception as exc:  # connection-level failure is a result too
        return {"status": f"ERR {type(exc).__name__}", "headers": {}, "code": ""}
    body = r.content or b""
    code = ""
    if b"<Code>" in body:
        try:
            code = body.decode("utf-8", "replace").split("<Code>")[1].split("</Code>")[0]
        except IndexError:
            code = ""
    keep = {}
    for h in ("Content-Length", "Content-Range", "ETag", "Last-Modified", "Accept-Ranges"):
        if h in r.headers:
            keep[h] = r.headers[h]
    out = {"status": r.status_code, "headers": keep, "code": code, "bytes": len(body)}
    if keep_body:
        out["body"] = body
    return out


def splice(endpoint: str) -> dict:
    """The corruption, end to end: resume a half-downloaded object across an overwrite.

    1. PUT v1, keep its ETag, GET bytes 0-4 — the client now holds five bytes.
    2. PUT v2 over the same key.
    3. GET bytes 5- with `If-Range: <v1 ETag>`.

    RFC 9110 13.1.5: false If-Range => the Range header MUST be ignored, so the
    server returns 200 and the whole of v2. If the server answers 206 with bytes
    5-9, the client appends v2's tail to v1's head.
    """
    c = client(endpoint)
    v1, v2 = b"0123456789", b"ABCDEFGHIJ"
    c.put_object(Bucket=BUCKET, Key=SPLICE_KEY, Body=v1)
    etag1 = c.head_object(Bucket=BUCKET, Key=SPLICE_KEY)["ETag"]
    head = send(endpoint, "GET", SPLICE_KEY, {"Range": "bytes=0-4"})
    c.put_object(Bucket=BUCKET, Key=SPLICE_KEY, Body=v2)
    etag2 = c.head_object(Bucket=BUCKET, Key=SPLICE_KEY)["ETag"]
    tail = send(endpoint, "GET", SPLICE_KEY, {"Range": "bytes=5-", "If-Range": etag1}, keep_body=True)
    body = tail.pop("body", b"")
    if tail["status"] == 206 and body:
        result = v1[:5] + body
    else:
        result = body or v2
    return {
        "etag_v1": etag1,
        "etag_v2": etag2,
        "head_status": head["status"],
        "tail_status": tail["status"],
        "tail_content_range": tail["headers"].get("Content-Range", "-"),
        "tail_bytes": body,
        "reassembled": result,
        "intact": result == v2,
    }


def rows(endpoint: str, etag: str) -> list[dict]:
    past = "Wed, 01 Jan 2020 00:00:00 GMT"
    future = "Fri, 01 Jan 2100 00:00:00 GMT"
    stale = '"0000000000000000000000000000000a"'
    cases = [
        ("GET", KEY, {}, "baseline, no header"),
        ("GET", KEY, {"Range": "bytes=0-3"}, "range, first 4 bytes"),
        ("GET", KEY, {"Range": "bytes=5-"}, "range, open-ended tail"),
        ("GET", KEY, {"Range": "bytes=50-60"}, "range past the end (10-byte object)"),
        ("GET", KEY, {"Range": "bytes=0-1,4-5"}, "two ranges in one request"),
        ("GET", EMPTY_KEY, {}, "empty object, no header"),
        ("GET", EMPTY_KEY, {"Range": "bytes=0-"}, "empty object, open range"),
        ("GET", KEY, {"If-Match": etag}, "If-Match, matching ETag"),
        ("GET", KEY, {"If-Match": stale}, "If-Match, stale ETag"),
        ("GET", KEY, {"If-Match": "*"}, "If-Match: * on an existing object"),
        ("GET", KEY, {"If-None-Match": etag}, "If-None-Match, matching ETag"),
        ("GET", KEY, {"If-None-Match": stale}, "If-None-Match, other ETag"),
        ("GET", KEY, {"If-Modified-Since": future}, "If-Modified-Since, future date"),
        ("GET", KEY, {"If-Unmodified-Since": past}, "If-Unmodified-Since, past date"),
        ("GET", KEY, {"Range": "bytes=5-", "If-Range": stale},
         "range + If-Range stale: resume must fall back to the whole object"),
        ("GET", KEY, {"Range": "bytes=5-", "If-Range": etag}, "range + If-Range matching"),
        ("GET", KEY, {"If-Match": etag, "If-Unmodified-Since": past},
         "If-Match true + If-Unmodified-Since false (AWS documents 200)"),
        ("GET", KEY, {"If-None-Match": etag, "If-Modified-Since": future},
         "If-None-Match false + If-Modified-Since true (AWS documents 304)"),
        ("HEAD", KEY, {"Range": "bytes=0-3"}, "HEAD with a range"),
        ("DELETE", KEY + "-missing", {"If-Match": stale}, "DELETE If-Match on a missing key"),
    ]
    out = []
    for method, key, headers, note in cases:
        res = send(endpoint, method, key, headers)
        out.append({"case": note, "method": method, "key": key, "headers_sent": headers, **res})
    client(endpoint).put_object(Bucket=BUCKET, Key=KEY, Body=BODY)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("endpoint")
    ap.add_argument("--label", default="endpoint")
    ap.add_argument("--json", dest="json_path")
    args = ap.parse_args()
    etag = setup(args.endpoint)
    res = rows(args.endpoint, etag)
    print(f"# {args.label}  {args.endpoint}  etag={etag}  run={dt.date.today()}")
    for r in res:
        h = r["headers"]
        print("\t".join([
            args.label,
            r["method"],
            r["case"],
            str(r["status"]),
            r["code"],
            h.get("Content-Range", "-"),
            h.get("Content-Length", "-"),
            str(r.get("bytes", "")),
        ]))
    sp = splice(args.endpoint)
    print(f"# splice: v1={sp['etag_v1']} v2={sp['etag_v2']} head={sp['head_status']} "
          f"tail={sp['tail_status']} {sp['tail_content_range']} intact={sp['intact']}")
    print(f"# reassembled: {sp['reassembled']!r}")
    if args.json_path:
        with open(args.json_path, "w") as fh:
            json.dump({"label": args.label, "etag": etag, "results": res, "splice": {k: (v.decode("latin-1") if isinstance(v, bytes) else v) for k, v in sp.items()}}, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
