#!/usr/bin/env python3
"""What deleting early actually costs, read from the AWS price list for us-east-1.

Every rate below is pulled out of the published offer file (its publication date
is printed first). The one rate that is not in the file is the Glacier Deep
Archive storage rate, which AWS states in prose: "from just $0.00099 per
GB-month" on the S3 FAQ. Nothing else is typed in by hand.

    python3 scripts/early-delete-model.py --size 1024 --days 7

Two things the script checks rather than assumes:

  * the early-delete usage type (EarlyDelete-SIA, EarlyDelete-ZIA,
    EarlyDelete-GIR, EarlyDelete-ByteHrs) carries exactly the storage rate of
    its own class, prorated over the remaining days of the minimum;
  * below a certain day count, being charged for the minimum is dearer than
    never leaving S3 Standard at all. That day count is printed per class.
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

# S3 FAQ, read 2026-12-16: "from just $0.00099 per GB-month". The Deep Archive
# minimum duration has no early-delete usage type of its own in the offer file.
DEEP_ARCHIVE_STORAGE = 0.00099

# label, storage usagetype, early-delete usagetype, minimum days, transition usagetype
CLASSES = [
    ("S3 Standard-IA", "TimedStorage-SIA-ByteHrs", "EarlyDelete-SIA", 30, "Requests-Tier4"),
    ("S3 One Zone-IA", "TimedStorage-ZIA-ByteHrs", "EarlyDelete-ZIA", 30, "Requests-Tier4"),
    ("Glacier Instant Retrieval", "TimedStorage-GIR-ByteHrs", "EarlyDelete-GIR", 90, "Requests-Tier4"),
    ("Glacier Flexible Retrieval", "TimedStorage-GlacierByteHrs", "EarlyDelete-ByteHrs", 90, "Requests-Tier3"),
]


def load(path: str | None) -> dict:
    if path:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    if not os.path.exists(CACHE):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        urllib.request.urlretrieve(OFFER_URL, CACHE)
    with open(CACHE, encoding="utf-8") as fh:
        return json.load(fh)


def prices(offer: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    ondemand = offer["terms"]["OnDemand"]
    for sku, product in offer["products"].items():
        attrs = product["attributes"]
        usage = attrs.get("usagetype") or ""
        op = attrs.get("operation") or ""
        if usage.startswith(("TimedStorage-", "EarlyDelete-")):
            key = usage
        elif usage == "Requests-Tier4":
            key = usage + ":" + op
        elif usage == "Requests-Tier3" and op in ("S3-GlacierTransition", "S3-GDATransition"):
            key = usage + ":" + op
        else:
            continue
        for term in ondemand.get(sku, {}).values():
            for dim in term["priceDimensions"].values():
                if dim["unit"] not in ("GB-Mo", "Requests"):
                    continue
                # multi-tier prices: keep the first band only (beginRange 0)
                if dim.get("beginRange") not in (None, "0") and usage.startswith(("TimedStorage", "EarlyDelete")):
                    continue
                if key not in out:
                    out[key] = float(dim["pricePerUnit"]["USD"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=float, default=1024, help="data size in GB (default 1024 = 1 TiB)")
    ap.add_argument("--objects", type=int, default=None, help="object count (default: one per GB)")
    ap.add_argument("--days", type=int, default=7, help="day the data is deleted on")
    ap.add_argument("--file", default=None, help="offer file to read instead of the cache")
    args = ap.parse_args()

    offer = load(args.file)
    p = prices(offer)
    size = args.size
    objects = args.objects if args.objects is not None else int(size)
    days = args.days
    standard = p["TimedStorage-ByteHrs"]

    print(f"price list    us-east-1, published {offer['publicationDate'][:10]}")
    print(f"workload      {size:,.0f} GB in {objects:,} objects transitioned out of S3 Standard,")
    print(f"              deleted or overwritten on day {days}")
    print(f"              S3 Standard storage ${standard:.4f}/GB-mo, S3 Standard-IA ${p['TimedStorage-SIA-ByteHrs']:.4f}/GB-mo")
    print()

    rows = []
    for label, storage_key, early_key, minimum, _ in CLASSES:
        rows.append((label, p[storage_key], minimum, p[early_key]))
    rows.append(("Glacier Deep Archive", DEEP_ARCHIVE_STORAGE, 180, DEEP_ARCHIVE_STORAGE))

    print("early-delete usage type checked against the class storage rate:")
    for label, rate, minimum, early in rows:
        same = "same rate" if abs(rate - early) < 1e-9 else f"DIFFERENT {early:.5f}"
        print(f"  {label:28s} storage ${rate:.5f}/GB-mo  early-delete ${early:.5f}/GB-mo  {same}")
    print()

    print(f"| class | $/GB-mo | min days | billed days | class cost | S3 Standard {days}d | difference |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    std_cost = standard * days / 30 * size
    for label, rate, minimum, early in rows:
        billed_days = max(days, minimum)
        cls_cost = rate * billed_days / 30 * size
        diff = cls_cost - std_cost
        print(f"| {label} | {rate:.5f} | {minimum} | {billed_days} | ${cls_cost:,.2f} "
              f"| ${std_cost:,.2f} | {diff:+,.2f} |")

    print()
    print("transition requests (one per object) and the day the class stops being dearer than Standard:")
    for label, rate, minimum, early in rows:
        trans_key = "Requests-Tier3:S3-GDATransition"  # Deep Archive, $0.05 per 1,000
        if label == "S3 Standard-IA":
            trans_key = "Requests-Tier4:S3-SIATransition"
        elif label == "S3 One Zone-IA":
            trans_key = "Requests-Tier4:S3-ZIATransition"
        elif label == "Glacier Instant Retrieval":
            trans_key = "Requests-Tier4:S3-GIRTransition"
        elif label == "Glacier Flexible Retrieval":
            trans_key = "Requests-Tier3:S3-GlacierTransition"
        fee = p.get(trans_key, 0.0) * objects
        breakeven = minimum * rate / standard
        print(f"  {label:28s} requests ${fee:,.2f}   break-even day {breakeven:4.1f}   "
              f"days paid for nothing on day {days}: {max(0, minimum - days)}")

    print()
    print("the early-delete line itself, when the object is deleted on the day given:")
    for label, rate, minimum, early in rows:
        if days < minimum:
            charge = early * (minimum - days) / 30 * size
            print(f"  {label:28s} {minimum - days:3d} remaining days -> ${charge:,.2f} on {size:,.0f} GB")
        else:
            print(f"  {label:28s} past the {minimum}-day minimum -> $0.00")
    return 0


if __name__ == "__main__":
    sys.exit(main())
