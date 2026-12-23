#!/usr/bin/env python3
"""Deleting every version of a bucket with DeleteObjects, measured against one endpoint.

    python3 scripts/batch-delete-versions.py --endpoint http://127.0.0.1:15000 --label moto
    python3 scripts/batch-delete-versions.py --endpoint http://127.0.0.1:18333 --label seaweedfs

`DeleteObjects` takes at most 1,000 keys per request and, on a versioned bucket, deletes
nothing you can free unless every entry carries the `VersionId` the listing gave you. This
probe creates a versioned bucket, writes N objects x V versions, walks them with
`ListObjectVersions`, then deletes every version in batches of 1,000 — counting HTTP
requests, wall time and keys per second. It then asks the four questions a cleanup script
gets wrong: 1,001 keys in one call, a version ID that does not exist, a request without the
Content-MD5 header AWS documents as required, and a delete that omits the version ID.
"""
from __future__ import annotations

import argparse
import time
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ACCESS = "probeaccesskey"
SECRET = "probeaccesssecret"
REGION = "us-east-1"
BODY = b"x" * 1024


def client(endpoint: str, counter: list):
    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=ACCESS,
        aws_secret_access_key=SECRET,
        region_name=REGION,
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 1}),
    )

    def before_send(request, **kwargs):
        q = request.url.split("?", 1)[1] if "?" in request.url else ""
        q = "&".join(sorted(p.split("=")[0] for p in q.split("&") if p))
        counter.append((request.method, q))

    s3.meta.events.register("before-send.s3.*", before_send)
    return s3


def calls(counter):
    out = {}
    for k in counter:
        out[k] = out.get(k, 0) + 1
    return ", ".join(f"{m} ?{q or '-'}: {n}" for (m, q), n in sorted(out.items()))


def err(e: ClientError):
    r = e.response
    return f"{r['ResponseMetadata']['HTTPStatusCode']} {r.get('Error', {}).get('Code')}: {r.get('Error', {}).get('Message')}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--label", default="")
    ap.add_argument("--bucket", default=None)
    ap.add_argument("--objects", type=int, default=1000)
    ap.add_argument("--versions", type=int, default=3)
    ap.add_argument("--batch", type=int, default=1000)
    ap.add_argument("--per-key-sample", type=int, default=300,
                    help="versions deleted one DELETE at a time, for the contrast; 0 to skip")
    ap.add_argument("--marker-pages", type=int, default=600,
                    help="versions + delete markers created to test the 1,000-entry page; 0 to skip")
    a = ap.parse_args()
    bucket = a.bucket or f"bdv-{uuid.uuid4().hex[:8]}"
    counter: list = []
    s3 = client(a.endpoint, counter)
    print(f"endpoint {a.endpoint} ({a.label}) bucket {bucket}")

    s3.create_bucket(Bucket=bucket)
    s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})

    # Write N keys, V versions each.
    t0 = time.monotonic()
    for i in range(a.objects):
        for v in range(a.versions):
            s3.put_object(Bucket=bucket, Key=f"logs/{i:06d}.bin", Body=BODY + str(v).encode())
    put_s = time.monotonic() - t0
    written = a.objects * a.versions
    print(f"wrote {written} versions ({a.objects} keys x {a.versions}) in {put_s:.1f}s")

    # Walk every version.
    counter.clear()
    t0 = time.monotonic()
    pages, versions, markers, ids = 0, 0, 0, []
    kw = {"Bucket": bucket, "MaxKeys": 1000}
    while True:
        r = s3.list_object_versions(**kw)
        pages += 1
        for v in r.get("Versions", []):
            versions += 1
            ids.append({"Key": v["Key"], "VersionId": v["VersionId"]})
        markers += len(r.get("DeleteMarkers", []))
        if not r.get("IsTruncated"):
            break
        kw["KeyMarker"] = r["NextKeyMarker"]
        kw["VersionIdMarker"] = r["NextVersionIdMarker"]
    list_s = time.monotonic() - t0
    list_calls = list(counter)
    print(f"\nlisting: {pages} page(s), {versions} versions, {markers} delete markers, "
          f"{len(list_calls)} HTTP request(s), {list_s * 1000:.0f} ms")
    print(f"  calls: {calls(list_calls)}")

    # Delete every version, in batches.
    counter.clear()
    t0 = time.monotonic()
    batches, deleted, errs = 0, 0, []
    for i in range(0, len(ids), a.batch):
        chunk = ids[i:i + a.batch]
        r = s3.delete_objects(Bucket=bucket, Delete={"Objects": chunk, "Quiet": True})
        batches += 1
        deleted += len(r.get("Deleted", [])) or len(chunk)
        for e in r.get("Errors", []):
            errs.append(e)
    del_s = time.monotonic() - t0
    del_calls = list(counter)
    print(f"\ndelete: {batches} DeleteObjects call(s) for {len(ids)} versions, {del_s * 1000:.0f} ms, "
          f"{len(ids) / del_s:,.0f} versions/s")
    print(f"  calls: {calls(del_calls)}")
    if errs:
        print(f"  per-key errors: {len(errs)} first: {errs[0]}")

    # What is left.
    r = s3.list_object_versions(Bucket=bucket, MaxKeys=1000)
    left_v, left_m = len(r.get("Versions", [])), len(r.get("DeleteMarkers", []))
    print(f"  remaining after delete: {left_v} versions, {left_m} delete markers "
          f"(isTruncated={r.get('IsTruncated')})")

    # Same work, one request per version, for the contrast.
    if a.per_key_sample:
        counter.clear()
        n = a.per_key_sample
        s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        for i in range(n):
            s3.put_object(Bucket=bucket, Key=f"onebyone/{i:05d}.bin", Body=BODY)
        ids = []
        kw = {"Bucket": bucket, "Prefix": "onebyone/", "MaxKeys": 1000}
        while True:
            r = s3.list_object_versions(**kw)
            ids += [{"Key": v["Key"], "VersionId": v["VersionId"]} for v in r.get("Versions", [])]
            if not r.get("IsTruncated"):
                break
            kw["KeyMarker"] = r["NextKeyMarker"]
            kw["VersionIdMarker"] = r["NextVersionIdMarker"]
        counter.clear()
        t0 = time.monotonic()
        for o in ids:
            s3.delete_object(Bucket=bucket, Key=o["Key"], VersionId=o["VersionId"])
        one_s = time.monotonic() - t0
        print(f"\none DELETE per version: {len(ids)} versions in {one_s * 1000:.0f} ms, "
              f"{len(ids) / one_s:,.0f} versions/s, {len(counter)} HTTP request(s)")

    # --- pages when delete markers share the 1,000-entry limit -----------------
    if a.marker_pages:
        n = a.marker_pages
        s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        for i in range(n):
            s3.put_object(Bucket=bucket, Key=f"pages/{i:05d}", Body=b"x" * 10)
        for i in range(n):
            s3.delete_object(Bucket=bucket, Key=f"pages/{i:05d}")
        pages, vs, ms = 0, 0, 0
        kw = {"Bucket": bucket, "Prefix": "pages/", "MaxKeys": 1000}
        while True:
            r = s3.list_object_versions(**kw)
            pages += 1
            vs += len(r.get("Versions", []))
            ms += len(r.get("DeleteMarkers", []))
            if not r.get("IsTruncated"):
                break
            kw["KeyMarker"] = r["NextKeyMarker"]
            kw["VersionIdMarker"] = r["NextVersionIdMarker"]
        print(f"\npage limit: {n} current versions + {n} delete markers ({n * 2} entries) "
              f"listed in {pages} page(s) — {vs} versions, {ms} markers "
              f"({'markers count' if pages > 1 else 'markers cost nothing'})")

    # --- the four questions a cleanup script gets wrong -------------------------
    probe = f"probe-{uuid.uuid4().hex[:6]}"
    s3.put_object(Bucket=bucket, Key=probe, Body=b"one")
    s3.put_object(Bucket=bucket, Key=probe, Body=b"two")
    pv = s3.list_object_versions(Bucket=bucket, Prefix=probe).get("Versions", [])

    print("\nQ1: 1,001 keys in one DeleteObjects call")
    big = [{"Key": f"ghost-{i:04d}", "VersionId": "v"} for i in range(1001)]
    try:
        r = s3.delete_objects(Bucket=bucket, Delete={"Objects": big})
        print(f"  accepted: {len(r.get('Deleted', []))} deleted, {len(r.get('Errors', []))} errors")
    except ClientError as e:
        print("  " + err(e))

    print("\nQ2: a VersionId that does not exist")
    try:
        r = s3.delete_objects(Bucket=bucket, Delete={"Objects": [
            {"Key": probe, "VersionId": "00000000000000000000000000000000"}]})
        print(f"  200, Deleted={r.get('Deleted')} Errors={r.get('Errors')}")
    except ClientError as e:
        print("  " + err(e))

    print("\nQ3: DeleteObjects with the Content-MD5 header stripped")
    def strip_md5(request, **kwargs):
        request.headers.pop("Content-MD5", None)
        request.headers.pop("content-md5", None)
    s3.meta.events.register("before-send.s3.DeleteObjects", strip_md5)
    try:
        r = s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": "no-md5-probe"}]})
        print(f"  accepted without Content-MD5: {r['ResponseMetadata']['HTTPStatusCode']}")
    except ClientError as e:
        print("  " + err(e))
    finally:
        s3.meta.events.unregister("before-send.s3.DeleteObjects", strip_md5)

    print("\nQ4: DeleteObjects on the versioned key with no VersionId")
    try:
        r = s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": probe}]})
        d = (r.get("Deleted") or [{}])[0]
        print(f"  response Deleted entry: {d}")
    except ClientError as e:
        print("  " + err(e))

    r = s3.list_object_versions(Bucket=bucket, Prefix=probe)
    print(f"  probe key now: {len(r.get('Versions', []))} versions, "
          f"{len(r.get('DeleteMarkers', []))} delete markers "
          f"(was {len(pv)} versions, 0 markers)")


if __name__ == "__main__":
    main()
