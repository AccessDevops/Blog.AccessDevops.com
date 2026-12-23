#!/usr/bin/env python3
"""Price a bulk deletion of noncurrent versions from the AWS offer file, never typed in.

    python3 scripts/batch-delete-cost.py --versions 1000000 --size-mib 5 \
        --rate 118 --rate-label "SeaweedFS 4.50" --rate2 6241 --rate2-label "moto 5.2.7"

Prices are read from `.cache/s3-us-east-1.json` (the us-east-1 offer file). Requests are
counted the way the API counts them: `ListObjectVersions` returns at most 1,000 entries per
page and `DeleteObjects` takes at most 1,000 keys per request.
"""
from __future__ import annotations

import argparse
import json
import pathlib

OFFER = pathlib.Path(__file__).resolve().parents[1] / ".cache" / "s3-us-east-1.json"


def price(desc_needle: str, skip: tuple[str, ...] = ()) -> tuple[float, str]:
    d = json.loads(OFFER.read_text())
    for term in d["terms"]["OnDemand"].values():
        for v in term.values():
            for pd in v.get("priceDimensions", {}).values():
                desc = pd.get("description", "").strip()
                if desc_needle in desc and not any(s in desc for s in skip):
                    return float(pd["pricePerUnit"]["USD"]), desc
    raise SystemExit(f"no price dimension matching {desc_needle!r} in {OFFER}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versions", type=int, default=1_000_000)
    ap.add_argument("--size-mib", type=float, default=5.0)
    ap.add_argument("--page", type=int, default=1000)
    ap.add_argument("--batch", type=int, default=1000)
    ap.add_argument("--rate", type=float, default=0.0, help="measured DeleteObjects rate, versions/s")
    ap.add_argument("--rate-label", default="")
    ap.add_argument("--rate2", type=float, default=0.0)
    ap.add_argument("--rate2-label", default="")
    a = ap.parse_args()

    d = json.loads(OFFER.read_text())
    t1, t1_desc = price("$0.005 per 1,000 PUT, COPY, POST, or LIST requests")
    t2, t2_desc = price("$0.004 per 10,000 GET and all other requests", skip=("Glacier", "Intelligent", "One Zone", "Infrequent"))
    st, st_desc = price("$0.023 per GB - first 50 TB")

    gib = a.versions * a.size_mib / 1024
    pages = -(-a.versions // a.page)
    batches = -(-a.versions // a.batch)
    list_usd = pages * t1
    del_post_usd = batches * t1
    print(f"offer file: {d.get('publicationDate')} version {d.get('version')}")
    print(f"  storage   {st} per GB-Mo   <- {st_desc}")
    print(f"  tier 1    {t1} per request  <- {t1_desc}")
    print(f"  tier 2    {t2} per request  <- {t2_desc}")
    print(f"\n{a.versions:,} versions x {a.size_mib:g} MiB = {gib:,.2f} GiB")
    print(f"  storage per month          ${gib * st:,.2f}")
    print(f"  ListObjectVersions         {pages:,} pages (1,000 entries each)  ${list_usd:,.3f}")
    print(f"  DeleteObjects as POST      {batches:,} requests (1,000 keys each) ${del_post_usd:,.3f}")
    print(f"  DeleteObjects as DELETE    {batches:,} requests                  $0.000")
    print(f"  one DELETE per version     {a.versions:,} requests"
          f"                  ${a.versions * t1:,.2f} (if billed as tier 1)")
    for rate, label in ((a.rate, a.rate_label), (a.rate2, a.rate2_label)):
        if rate:
            secs = a.versions / rate
            print(f"  wall clock at {rate:,.0f} versions/s ({label}): {secs:,.0f} s = {secs / 3600:,.2f} h")
    print(f"  3,500 DELETE/s per prefix  {a.versions / 3500:,.0f} s at the documented ceiling, unbatched")


if __name__ == "__main__":
    main()
