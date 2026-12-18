#!/usr/bin/env python3
"""What a recursive LIST poll costs, measured on a real endpoint.

Creates N objects in a bucket, walks it with ListObjectsV2 the way a polling
script does, counts the HTTP requests the walk emitted (a botocore
``before-send`` hook, not an estimate), then prices that walk with the rates in
the AWS offer file for us-east-1.

    python3 scripts/list-poll-cost.py --endpoint http://127.0.0.1:18333 \\
        --bucket listpoll --objects 2500 --interval 4 --pages 1000

The measured rows (objects, pages, HTTP requests, wall time) come from the
endpoint. The priced rows are arithmetic: the script refuses to guess a price
and exits if the offer file has no Requests-Tier1 entry.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cache", "s3-us-east-1.json")


def load_price(path: str | None) -> tuple[str, str, float, float]:
    fh = open(path or CACHE, encoding="utf-8")
    with fh as f:
        offer = json.load(f)
    ondemand = offer["terms"]["OnDemand"]
    tier1 = tier2 = inventory = None
    for sku, product in offer["products"].items():
        usage = product["attributes"].get("usagetype")
        dims = [d for t in ondemand.get(sku, {}).values() for d in t["priceDimensions"].values()]
        if not dims:
            continue
        price = float(dims[0]["pricePerUnit"]["USD"])
        if usage == "Requests-Tier1":
            tier1 = price
        elif usage == "Requests-Tier2":
            tier2 = price
        elif usage == "Inventory-ObjectsListed":
            inventory = price
    if tier1 is None:
        sys.exit("offer file has no Requests-Tier1 entry — refusing to invent a price")
    return str(offer.get("publicationDate")), str(offer.get("version")), tier1, inventory or 0.0


def make_client(endpoint: str, counter: dict):
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id="probeaccesskey",
        aws_secret_access_key="probeaccesssecret",
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    def before_send(request, **kwargs):
        counter["http"] += 1
        query = str(getattr(request, "url", "")).split("?", 1)
        shape = "list-type=2" if len(query) > 1 and "list-type=2" in query[1] else "other"
        counter["ops"][shape] = counter["ops"].get(shape, 0) + 1

    client.meta.events.register("before-send.s3.*", before_send)
    return client


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", default="http://127.0.0.1:18333")
    ap.add_argument("--bucket", default="listpoll")
    ap.add_argument("--objects", type=int, default=2500)
    ap.add_argument("--interval", type=int, default=4, help="poll interval in minutes")
    ap.add_argument("--pages", type=int, default=1000, help="pages per walk to price")
    ap.add_argument("--price-list", default=None)
    args = ap.parse_args()

    pub, version, tier1, inventory = load_price(args.price_list)
    counter = {"http": 0, "ops": {}}
    s3 = make_client(args.endpoint, counter)

    try:
        s3.create_bucket(Bucket=args.bucket)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            raise

    # Clean slate so the object count is exactly what was asked for.
    existing = []
    token = None
    while True:
        kw = {"Bucket": args.bucket, "MaxKeys": 1000}
        if token:
            kw["ContinuationToken"] = token
        resp = s3.list_objects_v2(**kw)
        existing += [o["Key"] for o in resp.get("Contents", [])]
        if not resp.get("IsTruncated"):
            break
        token = resp.get("NextContinuationToken")
    for i in range(0, len(existing), 1000):
        s3.delete_objects(
            Bucket=args.bucket,
            Delete={"Objects": [{"Key": k} for k in existing[i : i + 1000]], "Quiet": True},
        )

    payload = b'{"event":"probe","bytes":64}\n' + b" " * 27
    put_start = time.perf_counter()
    for i in range(args.objects):
        key = f"logs/2026/12/18/{i:07d}.json"
        s3.put_object(Bucket=args.bucket, Key=key, Body=payload)
    put_secs = time.perf_counter() - put_start

    # The measured walk: exactly what a polling script does every interval.
    counter["http"] = 0
    counter["ops"] = {}
    pages = keys = 0
    walk_start = time.perf_counter()
    token = None
    while True:
        kw = {"Bucket": args.bucket, "MaxKeys": 1000}
        if token:
            kw["ContinuationToken"] = token
        resp = s3.list_objects_v2(**kw)
        pages += 1
        keys += len(resp.get("Contents", []))
        if not resp.get("IsTruncated"):
            break
        token = resp.get("NextContinuationToken")
    walk_secs = time.perf_counter() - walk_start
    http_requests = counter["http"]
    per_page_ms = walk_secs * 1000 / pages

    walks_per_day = 1440 / args.interval
    monthly_requests = walks_per_day * 30 * args.pages
    monthly_cost = monthly_requests * tier1
    inventory_objects = args.pages * 1000
    daily_inventory = inventory_objects * 30 * inventory
    weekly_inventory = inventory_objects * (365 / 7 / 12) * inventory
    one_page_requests = walks_per_day * 30
    one_page_cost = one_page_requests * tier1
    walk_hours_day = walks_per_day * (per_page_ms * args.pages / 1000) / 3600

    print(f"endpoint        {args.endpoint}")
    print(f"bucket          {args.bucket}, {args.objects:,} objects of {len(payload)} bytes")
    print(f"put phase       {put_secs:.2f} s for {args.objects:,} PUTs ({args.objects / put_secs:,.0f}/s)")
    print()
    print("measured walk (ListObjectsV2, MaxKeys=1000, continuation tokens):")
    print(f"  objects returned     {keys:,}")
    print(f"  pages                {pages}")
    print(f"  HTTP requests        {http_requests}  {counter['ops']}")
    print(f"  wall time            {walk_secs * 1000:,.1f} ms  ({per_page_ms:,.2f} ms per page)")
    print()
    print(f"price list      publication {pub}, version {version}, us-east-1")
    print(f"                Requests-Tier1 (PUT, COPY, POST, LIST) ${tier1 * 1000:.4f} per 1,000 requests")
    print(f"                Inventory-ObjectsListed ${inventory * 1_000_000:.4f} per million objects")
    print()
    print(f"priced scenario: full walk of a {inventory_objects:,}-object bucket "
          f"({args.pages:,} pages), every {args.interval} min")
    print(f"  walks per day        {walks_per_day:,.0f}")
    print(f"  LIST requests / mo   {monthly_requests:,.0f}")
    print(f"  LIST bill / mo       ${monthly_cost:,.2f}")
    print(f"  wall clock / day     {walk_hours_day:,.2f} h at the measured {per_page_ms:.2f} ms per page")
    print()
    print(f"alternatives for the same bucket:")
    print(f"  one-page poll        {one_page_requests:,.0f} LIST/mo -> ${one_page_cost:,.2f}/mo "
          f"(keys sort by date, list only the newest prefix)")
    print(f"  S3 Inventory daily   {inventory_objects * 30 / 1_000_000:,.1f}M objects listed/mo "
          f"-> ${daily_inventory:,.2f}/mo")
    print(f"  S3 Inventory weekly  {inventory_objects * (365 / 7 / 12) / 1_000_000:,.1f}M objects listed/mo "
          f"-> ${weekly_inventory:,.2f}/mo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
