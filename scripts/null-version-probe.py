#!/usr/bin/env python3
"""Measure what a versioning-suspended window does to a key, step by step.

Runs the same six-step sequence against any S3-compatible endpoint and prints,
after every step, the key's complete version inventory: version ID, size,
whether it is current. The point is the `null` version — a slot that is not a
version ID like the others, cannot be protected by a second write, and is
destroyed by a plain `PUT` or `DELETE` while versioning is suspended.

    python3 scripts/null-version-probe.py --endpoint http://127.0.0.1:18333 \
        --bucket nvprobe --access probeaccesskey --secret probeaccesssecret

Nothing here is AWS-specific: the sequence runs unchanged on moto, SeaweedFS,
MinIO or a real bucket. Pass --region us-east-1 everywhere; only AWS cares.
"""
from __future__ import annotations

import argparse
import sys

import boto3
from botocore.config import Config


def client(args):
    return boto3.client(
        "s3",
        endpoint_url=args.endpoint,
        aws_access_key_id=args.access,
        aws_secret_access_key=args.secret,
        region_name=args.region,
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 1}),
    )


def call(name, fn, *a, **kw):
    try:
        resp = fn(*a, **kw)
    except Exception as exc:  # the error text is part of the measurement
        r = getattr(exc, "response", None)
        if isinstance(r, dict):
            code = r.get("Error", {}).get("Code", "")
            http = r.get("ResponseMetadata", {}).get("HTTPStatusCode", "")
            msg = r.get("Error", {}).get("Message", "")
            print(f"{name:<38} {http:<4} {code:<22} {msg}")
        else:
            print(f"{name:<38} {'':<4} {'client-error':<22} {exc}")
        return None
    http = resp.get("ResponseMetadata", {}).get("HTTPStatusCode", "")
    vid = resp.get("VersionId", "(absent)")
    print(f"{name:<38} {http:<4} {str(vid):<22}")
    return resp


def inventory(c, bucket, key, label):
    """Print every version of one key, current or not."""
    resp = c.list_object_versions(Bucket=bucket, Prefix=key)
    versions = [v for v in (resp.get("Versions") or []) if v["Key"] == key]
    markers = [m for m in (resp.get("DeleteMarkers") or []) if m["Key"] == key]
    total = sum(int(v.get("Size", 0)) for v in versions)
    print(f"  [{label}] {len(versions)} version(s), {len(markers)} marker(s), {total} bytes")
    for v in versions:
        vid = v["VersionId"]
        shown = vid if vid == "null" else vid[:16] + "..."
        print(f"    version  {shown:<22} {int(v.get('Size', 0)):>9} B  latest={v.get('IsLatest')}")
    for m in markers:
        vid = m["VersionId"]
        shown = vid if vid == "null" else vid[:16] + "..."
        print(f"    marker   {shown:<22} {'-':>9}    latest={m.get('IsLatest')}")
    return versions, markers


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--endpoint", required=True)
    p.add_argument("--bucket", default="nvprobe")
    p.add_argument("--key", default="reports/q4.pdf")
    p.add_argument("--access", default="probeaccesskey")
    p.add_argument("--secret", default="probeaccesssecret")
    p.add_argument("--region", default="us-east-1")
    args = p.parse_args()

    c = client(args)
    print(f"# endpoint {args.endpoint}  bucket {args.bucket}  key {args.key}")
    print(f"{'step':<38} {'http':<4} x-amz-version-id returned\n")

    try:
        c.create_bucket(Bucket=args.bucket)
    except Exception:
        pass
    # Start from a clean key so a previous run cannot be mistaken for this one.
    for v in (c.list_object_versions(Bucket=args.bucket, Prefix=args.key).get("Versions") or []):
        if v["Key"] == args.key:
            c.delete_object(Bucket=args.bucket, Key=args.key, VersionId=v["VersionId"])
    for m in (c.list_object_versions(Bucket=args.bucket, Prefix=args.key).get("DeleteMarkers") or []):
        if m["Key"] == args.key:
            c.delete_object(Bucket=args.bucket, Key=args.key, VersionId=m["VersionId"])

    a, b, d = b"A" * (5 * 1024 * 1024), b"B" * (3 * 1024 * 1024), b"D" * (7 * 1024 * 1024)

    call("PutBucketVersioning Enabled", c.put_bucket_versioning,
         Bucket=args.bucket, VersioningConfiguration={"Status": "Enabled"})
    call("PUT 5 MiB (versioning on)", c.put_object, Bucket=args.bucket, Key=args.key, Body=a)
    inventory(c, args.bucket, args.key, "before suspension")

    call("PutBucketVersioning Suspended", c.put_bucket_versioning,
         Bucket=args.bucket, VersioningConfiguration={"Status": "Suspended"})
    call("PUT 3 MiB (suspended)", c.put_object, Bucket=args.bucket, Key=args.key, Body=b)
    call("PUT 7 MiB (suspended, same key)", c.put_object, Bucket=args.bucket, Key=args.key, Body=d)
    inventory(c, args.bucket, args.key, "after two writes while suspended")

    call("PutBucketVersioning Enabled", c.put_bucket_versioning,
         Bucket=args.bucket, VersioningConfiguration={"Status": "Enabled"})
    call("PUT 5 MiB (re-enabled)", c.put_object, Bucket=args.bucket, Key=args.key, Body=a)
    inventory(c, args.bucket, args.key, "after re-enabling + one write")

    call("GET versionId=null", c.get_object, Bucket=args.bucket, Key=args.key, VersionId="null")
    call("HEAD (no versionId)", c.head_object, Bucket=args.bucket, Key=args.key)

    call("DELETE versionId=null", c.delete_object,
         Bucket=args.bucket, Key=args.key, VersionId="null")
    inventory(c, args.bucket, args.key, "after deleting the null version")

    # Second key: the same DELETE while versioning is still suspended.
    k2 = args.key.replace("q4.pdf", "q3.pdf")
    call("PutBucketVersioning Suspended", c.put_bucket_versioning,
         Bucket=args.bucket, VersioningConfiguration={"Status": "Suspended"})
    call("PUT 5 MiB on second key", c.put_object, Bucket=args.bucket, Key=k2, Body=a)
    call("DELETE no versionId (suspended)", c.delete_object, Bucket=args.bucket, Key=k2)
    inventory(c, args.bucket, k2, "second key after plain DELETE while suspended")
    call("GET versionId=null on second key", c.get_object,
         Bucket=args.bucket, Key=k2, VersionId="null")
    return 0


if __name__ == "__main__":
    sys.exit(main())
