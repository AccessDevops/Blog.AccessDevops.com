#!/usr/bin/env python3
"""What versioning actually costs, measured instead of assumed.

Uploads the same payload N times to a versioning-enabled bucket and prints what
the service says it now stores: one version per write, each carrying the whole
object. AWS documents the model ("Each version of an object is the entire
object; it is not just a diff from the previous version"), but a local server
also lets you watch the bytes land on disk, which no console will show you.

    python3 scripts/versioning-cost-probe.py --endpoint http://127.0.0.1:18333 \\
        --bucket vcprobe --edits 50 --size 1MiB --data-dir /path/to/data

Every figure printed below comes from ListObjectVersions on the endpoint or from
`stat` on the data directory; nothing is computed from a guess. The cost line at
the end uses the AWS offer file for us-east-1 (publication date printed) and
never a typed-in price.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cache", "s3-us-east-1.json")


def parse_size(text: str) -> int:
    units = {"KB": 1000, "MB": 1000**2, "GB": 1000**3, "KIB": 1024, "MIB": 1024**2, "GIB": 1024**3}
    t = text.strip().upper()
    for suffix, mult in sorted(units.items(), key=lambda kv: -len(kv[0])):
        if t.endswith(suffix):
            return int(float(t[: -len(suffix)]) * mult)
    return int(t)


def dir_bytes(path: str | None) -> int:
    if not path or not os.path.isdir(path):
        return -1
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def price(table: str) -> tuple[float, str, str]:
    """(price, unit, offer version) straight from the published offer file."""
    with open(CACHE, encoding="utf-8") as fh:
        offer = json.load(fh)
    version = offer.get("version", "unknown")
    best = None
    for sku, product in offer["products"].items():
        attrs = product.get("attributes", {})
        if attrs.get("usagetype") != table or attrs.get("location") != "US East (N. Virginia)":
            continue
        for term in offer["terms"]["OnDemand"].get(sku, {}).values():
            for dim in term["priceDimensions"].values():
                usd = float(dim["pricePerUnit"]["USD"])
                # the highest volume tier is the last one listed; take the first
                # (lowest tier) and report it, the model below stays under 50 TB
                if best is None or usd > best[0]:
                    best = (usd, dim["unit"], version)
    return best or (0.0, "?", version)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--bucket", default="vcprobe")
    ap.add_argument("--key", default="reports/quarterly.pdf")
    ap.add_argument("--edits", type=int, default=50)
    ap.add_argument("--size", default="1MiB")
    ap.add_argument("--data-dir", default=None, help="the server's data directory, to measure disk bytes")
    ap.add_argument("--mutate", action="store_true",
                    help="change the last 8 bytes on every write, so versions differ — the near-identical case")
    ap.add_argument("--region", default="us-east-1")
    args = ap.parse_args()

    s3 = boto3.client(
        "s3",
        endpoint_url=args.endpoint,
        aws_access_key_id="probeaccesskey",
        aws_secret_access_key="probeaccesssecret",
        region_name=args.region,
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 2}),
    )

    size = parse_size(args.size)
    payload = (b"versioning-cost-probe payload\n" * (size // 30 + 1))[:size]
    md5 = hashlib.md5(payload).hexdigest()

    try:
        s3.create_bucket(Bucket=args.bucket)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            raise
    s3.put_bucket_versioning(Bucket=args.bucket, VersioningConfiguration={"Status": "Enabled"})
    state = s3.get_bucket_versioning(Bucket=args.bucket).get("Status")
    print(f"endpoint        {args.endpoint}")
    print(f"bucket          {args.bucket}  versioning={state}")
    print(f"payload         {size} bytes  md5={md5}")
    disk_before = dir_bytes(args.data_dir)
    print(f"disk before     {disk_before} bytes")
    if disk_before < 0:
        print("                (no --data-dir: the disk column is not measured this run)")

    etags = set()
    for i in range(1, args.edits + 1):
        body = payload if not args.mutate else payload[:-8] + f"v{i:06d}\n".encode()
        out = s3.put_object(Bucket=args.bucket, Key=args.key, Body=body, ContentType="application/pdf")
        etags.add(out.get("ETag", "").strip('"'))
    disk_after = dir_bytes(args.data_dir)
    print(f"disk after      {disk_after} bytes  (+{disk_after - disk_before})")

    versions = []
    token = None
    while True:
        kwargs = {"Bucket": args.bucket, "Prefix": args.key}
        if token:
            kwargs["KeyMarker"] = token
        page = s3.list_object_versions(**kwargs)
        versions.extend(page.get("Versions", []))
        if page.get("IsTruncated"):
            token = page.get("NextKeyMarker")
        else:
            break

    listed = sum(int(v["Size"]) for v in versions)
    print()
    print(f"{'version id':<28} {'size':>10}  etag")
    for v in versions[:3]:
        print(f"{v['VersionId'][:26]:<28} {int(v['Size']):>10}  {v['ETag'].strip(chr(34))}")
    if len(versions) > 3:
        print(f"{'... ' + str(len(versions) - 3) + ' more':<28}")
    print(f"{'total':<28} {listed:>10}  {len(versions)} versions, "
          f"{len(etags)} distinct ETag{'s' if len(etags) != 1 else ''}")

    current = s3.head_object(Bucket=args.bucket, Key=args.key)
    print(f"GET (no version)                {current['ContentLength']:>10}  {current['ETag'].strip(chr(34))}")

    listing = s3.list_objects_v2(Bucket=args.bucket, Prefix=args.key)
    shown = sum(int(o["Size"]) for o in listing.get("Contents", []))
    print(f"ListObjectsV2                   {shown:>10}  {len(listing.get('Contents', []))} key(s) — what a file list shows")

    # AWS refuses NoncurrentVersionExpiration with NewerNoncurrentVersions and no
    # Filter ("Amazon S3 generates an InvalidRequest error"). Ask two servers.
    with_filter = {
        "Rules": [
            {
                "ID": "keep-three",
                "Status": "Enabled",
                "Filter": {"Prefix": ""},
                "NoncurrentVersionExpiration": {
                    "NoncurrentDays": 30,
                    "NewerNoncurrentVersions": 3,
                },
            }
        ]
    }
    without_filter = {
        "Rules": [
            {
                "ID": "keep-three",
                "Status": "Enabled",
                "NoncurrentVersionExpiration": {
                    "NoncurrentDays": 30,
                    "NewerNoncurrentVersions": 3,
                },
            }
        ]
    }
    for label, cfg in (("Filter + NoncurrentDays + NewerNoncurrentVersions", with_filter),
                       ("NoncurrentDays + NewerNoncurrentVersions, no Filter", without_filter)):
        try:
            s3.put_bucket_lifecycle_configuration(Bucket=args.bucket, LifecycleConfiguration=cfg)
            print(f"lifecycle rule  {label:<52} 200 OK")
        except ClientError as exc:
            print(f"lifecycle rule  {label:<52} "
                  f"{exc.response['ResponseMetadata']['HTTPStatusCode']} {exc.response['Error']['Code']}")

    gb_month, unit, version = price("TimedStorage-ByteHrs")
    put_price, put_unit, _ = price("Requests-Tier1")
    total_gib = listed / 1024**3
    per_edit_gib = size / 1024**3
    print()
    print(f"offer version   {version}")
    print(f"storage price   ${gb_month:.3f} per {unit} (us-east-1, S3 Standard, first 50 TB)")
    print(f"billed          {total_gib:.6f} GiB in versions "
          f"= ${total_gib * gb_month:.4f}/month per key written {args.edits} times")
    print(f"one edition     {per_edit_gib:.6f} GiB = ${per_edit_gib * gb_month:.4f}/month")
    print(f"PUTs            {args.edits} x ${put_price * 1000:.3f}/1000 = ${args.edits * put_price:.6f}")
    if disk_after > 0:
        print(f"ratio           {listed / size:.2f} x the object size, "
              f"{listed / disk_after:.3f} x the on-disk bytes")
    else:
        print(f"ratio           {listed / size:.2f} x the object size")
    return 0


if __name__ == "__main__":
    sys.exit(main())
