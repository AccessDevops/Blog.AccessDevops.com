#!/usr/bin/env python3
"""Price a pile of delete markers against the versions they hide.

AWS documents that a delete marker's storage is the size of its key name, in
S3 Standard, and that every noncurrent version is billed as a whole object.
This prints both sides of that sentence from the published us-east-1 offer file,
so the comparison is dated and reproducible rather than remembered.

    python3 scripts/delete-marker-cost.py --deletes 1000000 --key-length 61 \
        --object-size 5MiB
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

PRICE_LIST_URL = (
    "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/us-east-1/index.json"
)
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cache", "s3-us-east-1.json")
GIB = 1024**3


def load(path: str | None) -> dict:
    if path:
        return json.load(open(path, encoding="utf-8"))
    if not os.path.exists(CACHE):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        urllib.request.urlretrieve(PRICE_LIST_URL, CACHE)
    return json.load(open(CACHE, encoding="utf-8"))


def prices(offer: dict) -> dict[str, float]:
    """usagetype -> USD, first dimension only: enough for the three lines used here."""
    out: dict[str, float] = {}
    ondemand = offer["terms"]["OnDemand"]
    for sku, product in offer["products"].items():
        usage = product["attributes"].get("usagetype") or ""
        for term in ondemand.get(sku, {}).values():
            for dim in term["priceDimensions"].values():
                if usage in ("TimedStorage-ByteHrs", "Requests-Tier1", "Requests-Tier2"):
                    out.setdefault(usage, float(dim["pricePerUnit"]["USD"]))
    return out


def size(text: str) -> int:
    t = text.strip().upper()
    for suffix, mult in (("KIB", 1024), ("MIB", 1024**2), ("GIB", 1024**3),
                         ("KB", 1000), ("MB", 1000**2), ("GB", 1000**3), ("B", 1)):
        if t.endswith(suffix):
            return int(float(t[: -len(suffix)]) * mult)
    return int(t)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--deletes", type=int, default=1_000_000, help="simple DELETEs, i.e. markers")
    ap.add_argument("--key-length", type=int, default=61, help="characters in the key, ASCII")
    ap.add_argument("--object-size", default="5MiB", help="size of the version each marker hides")
    ap.add_argument("--price-list", default=None)
    args = ap.parse_args()

    offer = load(args.price_list)
    p = prices(offer)
    storage = p["TimedStorage-ByteHrs"]      # $/GB-month, S3 Standard
    tier1 = p["Requests-Tier1"]              # $/request, PUT/COPY/POST/LIST
    tier2 = p["Requests-Tier2"]              # $/request, GET and all other requests

    obj = size(args.object_size)
    marker_gib = args.deletes * args.key_length / GIB
    hidden_gib = args.deletes * obj / GIB

    print(f"price list : {offer.get('publicationDate')}  (us-east-1, offer {offer.get('version')})")
    print(f"workload   : {args.deletes:,} simple DELETEs, {args.key_length}-character keys, "
          f"each hiding one {obj:,}-byte version")
    print()
    print(f"{'line':<42} {'quantity':>14} {'USD/month':>12}")
    print(f"{'delete markers, storage (key names)':<42} {marker_gib:>11.4f} GiB {marker_gib * storage:>11.4f}")
    print(f"{'the versions they hide, storage':<42} {hidden_gib:>11.2f} GiB {hidden_gib * storage:>11.2f}")
    print(f"{'the DELETE requests themselves':<42} {args.deletes:>14,} {args.deletes * tier2:>11.2f}")
    print(f"{'the same count as LIST requests':<42} {args.deletes:>14,} {args.deletes * tier1:>11.2f}")
    print()
    marker_cost = marker_gib * storage
    hidden_cost = hidden_gib * storage
    print(f"markers cost {hidden_cost / max(marker_cost, 1e-9):,.0f} times less than the data they hide; "
          f"the marker is not the bill.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
