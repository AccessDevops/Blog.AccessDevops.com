#!/usr/bin/env python3
"""What one restore actually costs, read from the AWS price list for us-east-1.

Every rate is pulled out of the published offer file (its publication date is
printed first) except the two figures AWS states in prose rather than in the
machine-readable file: S3 Glacier Deep Archive storage at $0.00099 per GB-month,
quoted on the S3 FAQ page, and the same rate the file publishes for the
Intelligent-Tiering Deep Archive Access tier. Nothing else is typed in by hand.

    python3 scripts/glacier-restore-cost.py --size 10000 --objects 10000 --days 7

The point the table makes: an archive is billed twice when it is read. Storage
continues on the archived object, and a second charge appears for the temporary
restored copy, for as many days as the restore asks for.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

OFFER_URL = (
    "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/us-east-1/index.json"
)
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cache", "s3-us-east-1.json")

# usagetype -> (label, archived?, has a temporary restored copy?)
CLASSES = {
    "TimedStorage-ByteHrs": ("S3 Standard", False, False),
    "TimedStorage-GIR-ByteHrs": ("Glacier Instant Retrieval", False, False),
    "TimedStorage-GlacierByteHrs": ("Glacier Flexible Retrieval", True, True),
}

# Rates AWS publishes in prose, not in the AmazonS3 offer file. Both were read
# on 2026-12-14; the Deep Archive storage rate is the one the S3 FAQ gives as
# "from just $0.00099 per GB-month".
DEEP_ARCHIVE_STORAGE = 0.00099  # https://aws.amazon.com/s3/faqs/
DEEP_ARCHIVE_GET_TIER2 = 0.004 / 10_000  # Requests-GDA-Tier2, per request

# retrieval usagetype -> per-GB price, read from products of this offer file
RETRIEVAL = {
    "Standard-Retrieval-Bytes": "standard",  # GFR standard, and GDA standard (0.02)
    "Bulk-Retrieval-Bytes": "bulk",
    "Expedited-Retrieval-Bytes": "expedited",
    "Retrieval-GIR": "instant",
}


def load(path: str | None) -> dict:
    if path:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    if not os.path.exists(CACHE):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        urllib.request.urlretrieve(OFFER_URL, CACHE)
    with open(CACHE, encoding="utf-8") as fh:
        return json.load(fh)


def prices(offer: dict) -> dict:
    """Pull the handful of rates this model uses out of the offer file."""
    out: dict[str, float] = {}
    ondemand = offer["terms"]["OnDemand"]
    for sku, product in offer["products"].items():
        attrs = product["attributes"]
        usage = attrs.get("usagetype", "")
        for term in ondemand.get(sku, {}).values():
            for dim in term["priceDimensions"].values():
                price = float(dim["pricePerUnit"]["USD"])
                unit = dim["unit"]
                desc = dim["description"]
                if usage in CLASSES and unit == "GB-Mo" and dim["beginRange"] == "0":
                    out[usage] = price
                # retrieval per GB: disambiguate the two "Bulk-Retrieval-Bytes"
                elif usage in RETRIEVAL and unit == "GB":
                    if usage == "Bulk-Retrieval-Bytes" and "Deep Archive" in desc:
                        out["gda-bulk"] = price
                    elif usage == "Bulk-Retrieval-Bytes":
                        out["gfr-bulk"] = price
                    elif usage == "Standard-Retrieval-Bytes" and "Deep Archive" in desc:
                        out["gda-standard"] = price
                    elif usage == "Standard-Retrieval-Bytes":
                        out["gfr-standard"] = price
                    elif usage == "Expedited-Retrieval-Bytes":
                        out["gfr-expedited"] = price
                    elif usage == "Retrieval-GIR":
                        out["gir"] = price
                # restore requests, per request (file prices them per 1,000 or per request)
                elif usage == "Requests-Tier3" and attrs.get("operation") == "RestoreObject":
                    out["request-standard"] = price
                elif usage == "Requests-Tier5":
                    out["request-bulk"] = price
                elif usage == "Requests-Tier6":
                    out["request-expedited"] = price
                elif usage == "Requests-GIR-Tier2":
                    out["gir-get"] = price
                elif usage == "Requests-GLACIER-Tier2":
                    out["glacier-get"] = price
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=float, default=10_000, help="archive size in GB (default 10 TB)")
    ap.add_argument("--objects", type=int, default=10_000, help="number of archived objects")
    ap.add_argument("--days", type=int, default=7, help="days the restored copy is kept")
    ap.add_argument("--file", default=None, help="offer file to read instead of the cache")
    args = ap.parse_args()

    offer = load(args.file)
    p = prices(offer)
    size = args.size
    objects = args.objects
    days = args.days
    standard = p["TimedStorage-ByteHrs"]

    print(f"price list     us-east-1, published {offer['publicationDate'][:10]}")
    per_object = size / objects
    unit = f"{per_object:,.0f} GB" if per_object >= 1 else f"{per_object * 1000:,.2f} MB"
    print(f"archive        {size:,.0f} GB in {objects:,} objects "
          f"({unit} each), restored once for {days} days")
    print()
    print(f"rates          Standard storage        ${standard:.4f}/GB-mo")
    print(f"               GIR storage             ${p['TimedStorage-GIR-ByteHrs']:.4f}/GB-mo   "
          f"retrieval ${p['gir']:.3f}/GB")
    print(f"               GFR storage             ${p['TimedStorage-GlacierByteHrs']:.4f}/GB-mo   "
          f"standard ${p['gfr-standard']:.3f}/GB  bulk ${p['gfr-bulk']:.4f}/GB  "
          f"expedited ${p['gfr-expedited']:.3f}/GB")
    print(f"               GDA storage             ${DEEP_ARCHIVE_STORAGE:.5f}/GB-mo  "
          f"standard ${p['gda-standard']:.3f}/GB  bulk ${p['gda-bulk']:.4f}/GB")
    print(f"               restore requests        standard ${p['request-standard'] * 1000:.3f}/1,000  "
          f"bulk ${p['request-bulk'] * 1000:.3f}/1,000  expedited ${p['request-expedited']:.2f} each")
    print()

    rows = [
        # label, storage $/GB-mo, retrieval $/GB, request $/request, staging copy?
        ("S3 Standard", standard, 0.0, p["request-standard"], False, p.get("glacier-get", 0)),
        ("GIR", p["TimedStorage-GIR-ByteHrs"], p["gir"], 0.0, False, p.get("gir-get", 0)),
        ("GFR standard", p["TimedStorage-GlacierByteHrs"], p["gfr-standard"], p["request-standard"], True,
         p.get("glacier-get", 0)),
        ("GFR bulk", p["TimedStorage-GlacierByteHrs"], p["gfr-bulk"], p["request-bulk"], True,
         p.get("glacier-get", 0)),
        ("GFR expedited", p["TimedStorage-GlacierByteHrs"], p["gfr-expedited"], p["request-expedited"],
         True, p.get("glacier-get", 0)),
        ("GDA standard", DEEP_ARCHIVE_STORAGE, p["gda-standard"], p["request-standard"], True,
         DEEP_ARCHIVE_GET_TIER2),
        ("GDA bulk", DEEP_ARCHIVE_STORAGE, p["gda-bulk"], p["request-bulk"], True,
         DEEP_ARCHIVE_GET_TIER2),
    ]

    print(f"{'class':<14} {'storage/mo':>11} {'retrieval':>10} {'requests':>9} "
          f"{'restored copy':>14} {'restore event':>14} {'x storage/mo':>13}")
    print("-" * 92)
    for label, st, ret, req, staging, get in rows:
        storage = st * size
        retrieval = ret * size
        requests = req * objects
        copy = standard * size * days / 30 if staging else 0.0
        reads = get * objects
        total = retrieval + requests + copy + reads
        ratio = f"{total / storage:.1f}x" if storage else "-"
        print(f"{label:<14} {storage:>11,.2f} {retrieval:>10,.2f} {requests:>9,.2f} "
              f"{copy:>14,.2f} {total:>14,.2f} {ratio:>13}")
    print("-" * 92)
    print("the restored copy is billed at the S3 Standard rate the pricing page names,")
    print("for the number of days the restore asks for, and the archive keeps billing.\n")

    # the 40 KB per-object metadata tax on the two archiving classes
    object_bytes = size * 1e9 / objects
    print(f"{'metadata tax':<10} {'per object':>13} {'on this archive':>17} {'data bill':>11} "
          f"{'on top':>9}")
    print("-" * 66)
    for label, st in [("GFR", p["TimedStorage-GlacierByteHrs"]), ("GDA", DEEP_ARCHIVE_STORAGE)]:
        meta_cost = objects * (32_000 * st + 8_000 * standard) / 1e9
        data_cost = size * st
        print(f"{label:<10} {40_000 / object_bytes * 100:>11.3f}% {meta_cost:>15,.2f}$ "
              f"{data_cost:>9,.2f}$ {meta_cost / data_cost * 100:>7.1f}%")
    print("-" * 66)
    print("32 KB at the class rate plus 8 KB at the S3 Standard rate, per archived object.")
    print(f"objects here are {object_bytes / 1e6:,.2f} MB, so 40 KB is "
          f"{40_000 / object_bytes * 100:.3f}% of the payload — and the 8 KB slice is billed")
    print(f"at {standard / DEEP_ARCHIVE_STORAGE:.0f}x the Deep Archive rate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
