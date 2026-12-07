#!/usr/bin/env python3
"""Probe what a DELETE without a versionId really does on a versioned bucket.

Runs the same sequence against any S3-compatible endpoint and prints one line per
step, with the status code and the headers that carry the answer. The point is
that `DELETE` answers 204 whether it removed bytes or merely created a marker,
and only the response headers and ListObjectVersions tell the two apart.

    python3 scripts/delete-marker-probe.py --endpoint http://127.0.0.1:15000 \
        --bucket dmprobe --access probeaccesskey --secret probeaccesssecret

    python3 scripts/delete-marker-probe.py --endpoint http://127.0.0.1:18340 \
        --bucket dmprobe --access probeaccesskey --secret probeaccesssecret

Nothing here is AWS-specific: the sequence runs unchanged on moto, SeaweedFS,
MinIO or a real bucket. Pass --region us-east-1 everywhere; only AWS cares.
"""
from __future__ import annotations

import argparse
import boto3
import sys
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


def hdrs(resp: dict) -> str:
    h = resp.get("ResponseMetadata", {}).get("HTTPHeaders", {})
    keep = []
    for name in ("x-amz-delete-marker", "x-amz-version-id", "x-amz-missing-meta", "etag"):
        if name in h:
            keep.append(f"{name}={h[name]}")
    return " ".join(keep)


def step(name: str, fn, *a, **kw):
    """Run one API call, print the status and the headers worth reading."""
    try:
        resp = fn(*a, **kw)
    except Exception as exc:  # the error itself is the measurement
        code = ""
        resp = getattr(exc, "response", None)
        if isinstance(resp, dict):
            code = resp.get("Error", {}).get("Code", "")
            status = resp.get("ResponseMetadata", {}).get("HTTPStatusCode", "")
            print(f"{name:<34} {status:<4} {code:<22} {hdrs(resp)}")
        else:
            print(f"{name:<34} {'':<4} {'client-error':<22} {exc}")
        return None
    status = resp.get("ResponseMetadata", {}).get("HTTPStatusCode", "")
    print(f"{name:<34} {status:<4} {'':<22} {hdrs(resp)}")
    return resp


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--endpoint", required=True)
    p.add_argument("--bucket", default="dmprobe")
    p.add_argument("--key", default="reports/q4.pdf")
    p.add_argument("--access", default="probeaccesskey")
    p.add_argument("--secret", default="probeaccesssecret")
    p.add_argument("--region", default="us-east-1")
    args = p.parse_args()

    c = client(args)
    print(f"# endpoint {args.endpoint}  bucket {args.bucket}\n")
    print(f"{'step':<34} {'code':<4} {'error':<22} headers")

    try:
        c.create_bucket(Bucket=args.bucket)
    except Exception:
        pass
    step("PutBucketVersioning Enabled", c.put_bucket_versioning,
         Bucket=args.bucket, VersioningConfiguration={"Status": "Enabled"})

    body = b"x" * (5 * 1024 * 1024)
    put = step("PutObject (5 MiB)", c.put_object, Bucket=args.bucket, Key=args.key, Body=body)
    v1 = (put or {}).get("VersionId")

    step("HeadObject before delete", c.head_object, Bucket=args.bucket, Key=args.key)

    d1 = step("DeleteObject (no versionId)", c.delete_object, Bucket=args.bucket, Key=args.key)
    marker1 = (d1 or {}).get("VersionId")

    step("HeadObject after delete", c.head_object, Bucket=args.bucket, Key=args.key)
    step("GetObject after delete", c.get_object, Bucket=args.bucket, Key=args.key)
    if v1:
        step(f"GetObject versionId={v1[:8]}", c.get_object,
             Bucket=args.bucket, Key=args.key, VersionId=v1)
    if marker1:
        step("GetObject on the marker id", c.get_object,
             Bucket=args.bucket, Key=args.key, VersionId=marker1)

    # A second, then a third DELETE of the same key: AWS stacks a new marker each time.
    step("DeleteObject again (1)", c.delete_object, Bucket=args.bucket, Key=args.key)
    step("DeleteObject again (2)", c.delete_object, Bucket=args.bucket, Key=args.key)

    # A key that never existed: on AWS the DELETE is still 204 and still writes a marker.
    ghost = "reports/never-written.txt"
    step("DeleteObject on a missing key", c.delete_object, Bucket=args.bucket, Key=ghost)
    ghost_list = c.list_object_versions(Bucket=args.bucket, Prefix=ghost)
    print(f"# markers on the never-written key: {len(ghost_list.get('DeleteMarkers', []) or [])}")

    resp = c.list_object_versions(Bucket=args.bucket, Prefix=args.key)
    versions = resp.get("Versions", []) or []
    markers = resp.get("DeleteMarkers", []) or []
    print(f"\n# ListObjectVersions: {len(versions)} version(s), {len(markers)} delete marker(s)")
    for v in versions:
        print(f"  version      {v['VersionId'][:24]:<26} {v.get('Size', 0):>9} bytes  {v['LastModified']}")
    for m in markers:
        print(f"  deletemarker {m['VersionId'][:24]:<26} {'-':>9}        {m['LastModified']}")

    # Removing the marker by id is what makes the object reappear.
    if markers:
        step("DeleteObject on marker id", c.delete_object,
             Bucket=args.bucket, Key=args.key, VersionId=markers[0]["VersionId"])
        step("HeadObject after marker removed", c.head_object, Bucket=args.bucket, Key=args.key)
        again = c.list_object_versions(Bucket=args.bucket, Prefix=args.key)
        print(f"# after removing one marker: {len(again.get('Versions', []) or [])} version(s), "
              f"{len(again.get('DeleteMarkers', []) or [])} delete marker(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
