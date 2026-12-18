---
title: "LIST is not free: how a polling script costs $54 a month"
description: "One recursive LIST poll of a million objects, every four minutes, bills 10.8M requests and $54 a month, measured locally and priced from the AWS offer file."
date: 2026-12-18
author: "Clement Baranger"
tags: ["s3", "cost", "operations"]
guide: s3-storage-pricing-comparison
related: [list-pagination-1000-pages, s3-total-cost-of-ownership]
---

A cron job that walks a bucket to find new files looks like the cheapest line of a cloud setup. S3 bills LIST at the same rate as PUT, and one call returns at most a thousand keys, so a bucket holding a million objects costs a thousand billed requests for a single look. Poll it every four minutes and the month holds 10.8 million LIST requests: $54.00 at the AWS us-east-1 list prices of 10 December 2026, plus 22.9 hours a day of wall clock at the page time measured below. Nothing failed, nothing alerted, and the invoice shows one ordinary `Requests-Tier1` line.

## The short version

- S3 charges LIST requests at the PUT rate: `Requests-Tier1`, $0.005 per 1,000 requests in us-east-1 at the published rate of 10 December 2026.
- One LIST returns 1,000 keys at most, so looking for new files in a 1,000,000-object bucket means 1,000 billed requests per walk. Measured on a local server: 2,500 objects took 3 pages, 3 HTTP requests and 687.7 ms.
- A full walk every four minutes is 360 walks a day, 10.8 million LIST requests a month, **$54.00**, and 22.9 hours a day spent listing at the measured 229 ms per page.
- Listing only the newest date prefix costs $0.05 a month; a daily S3 Inventory costs $0.075 a month for the same million objects; event notifications cost no LIST at all.
- Cloudflare R2 prices `ListObjects` as a Class A operation at $4.50 per million with the first million free each month, and rounds up to the next million: the same poll there is $45.00.

## What actually happens

`ListObjectsV2` is a paged call. Each response carries up to 1,000 keys and an `IsTruncated` flag; when it is true, the next request carries the `NextContinuationToken` from the previous response. Every one of those requests is an HTTP round trip and a billed request, which is why [one LIST returns 1,000 keys and a million-object bucket takes a thousand calls](/blog/list-pagination-1000-pages). Folders returned as `CommonPrefixes` count against the same thousand.

The billing rule is stated plainly on the [Amazon S3 pricing page](https://aws.amazon.com/s3/pricing/): "LIST requests for any storage class are charged at the same rate as S3 Standard PUT, COPY, and POST requests. DELETE and CANCEL requests are free." The same page adds that browsing the console incurs charges for GET, LIST and other requests "at the same rate as requests that are made using the API/SDK". The offer file for us-east-1, published 10 December 2026 under version `20261210175531`, names the line: `Requests-Tier1` — "$0.005 per 1,000 PUT, COPY, POST, or LIST requests". A LIST costs $0.000005, the same as a PUT, and twelve and a half times a GET at `Requests-Tier2` ($0.004 per 10,000).

To see the page count rather than assume it, the probe in `scripts/list-poll-cost.py` creates the objects on a local SeaweedFS server, walks them exactly as a polling script would, and counts the HTTP requests with a botocore `before-send` hook. Prices are read from the offer file, never typed in:

```bash
python3 scripts/list-poll-cost.py --endpoint http://127.0.0.1:18333 \
  --bucket listpoll --objects 2500 --interval 4 --pages 1000
```

```text
measured walk (ListObjectsV2, MaxKeys=1000, continuation tokens):
  objects returned     2,500
  pages                3
  HTTP requests        3  {'list-type=2': 3}
  wall time            687.7 ms  (229.22 ms per page)

priced scenario: full walk of a 1,000,000-object bucket (1,000 pages), every 4 min
  walks per day        360
  LIST requests / mo   10,800,000
  LIST bill / mo       $54.00
  wall clock / day     22.92 h at the measured 229.22 ms per page
```

![Flow diagram: a poller running every 4 minutes calls ListObjectsV2 on a 1,000,000-object bucket, which returns 1,000 pages and one LIST per page, making 10.8 million billed requests a month and a $54.00 AWS bill; comparison cards show $0.05 a month for polling only the newest prefix, $0.07 a month for a daily S3 Inventory, and the measured 3 pages and 687.7 ms for 2,500 objects on SeaweedFS](/diagrams/request-charges-list-is-not-free.svg)

One walk of a million-object bucket costs half a cent. 360 walks a day is $1.80; 10,800 walks a month is $54.00. The measured page time adds a cost no invoice shows: at 229 ms per page, 360 walks take 22.9 hours of wall clock every day, so the job either overlaps itself or lags behind its own schedule.

## Where it bites

**The charge hides inside a shared line.** LIST is billed as `Requests-Tier1` together with every PUT, COPY and POST, so a spike that looks like normal writes may be a listing loop; [where requests sit in the whole bill](/blog/s3-total-cost-of-ownership) is the wider view.

**A poll is rarely one request.** A script that loops over 200 tenant prefixes and lists each one to check for uploads issues 200 LISTs per wake-up, not 1. On a 5-minute timer that is 1.7 million requests a month ($8.64), and each prefix holding more than 1,000 keys multiplies it again.

**Console browsing is billed the same way.** Opening a folder of 100,000 objects is 100 LIST calls at the API rate, as the pricing page states. It is noise for one person; ten people with a folder open and a dashboard refreshing are the same bill as a script.

**The cheap fix only works if keys sort by time.** `StartAfter` and a prefix narrow the walk only when the key layout puts recent objects last — `logs/2026/12/18/...`, not `uploads/9f3a4c...`. A bucket of UUID keys has no newer prefix to list.

**S3 Inventory is a snapshot, not a live view.** The [Inventory documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-inventory.html) says inventories are generated daily or weekly (weekly on Sundays), give eventual consistency for PUT and DELETE, and can take up to 48 hours for the first report; querying with Athena is billed separately. It answers "what exists?", not "what arrived a minute ago?".

**R2 changes the shape of the price, not the direction.** Cloudflare's [R2 pricing](https://developers.cloudflare.com/r2/pricing/) puts `ListObjects` among Class A operations at $4.50 per million, includes 1 million Class A requests a month free, and rounds usage up to the next million. The same 10.8-million-request poll is 9.8 million billable, rounded to 10 million: $45.00.

## Doing it right

**1. Count what the poll actually requests.** Wrap the client with a botocore hook and walk the bucket once — the page count times the interval is the bill:

```python
import boto3

s3 = boto3.client("s3")
pages, token = 0, None
while True:
    kw = {"Bucket": "logs", "MaxKeys": 1000}
    if token:
        kw["ContinuationToken"] = token
    resp = s3.list_objects_v2(**kw)
    pages += 1
    if not resp.get("IsTruncated"):
        break
    token = resp.get("NextContinuationToken")

monthly = pages * (1440 / 4) * 30 * 0.005 / 1000
print(f"{pages} pages per walk, ${monthly:.2f} a month every 4 minutes")
```

**2. List only the newest prefix.** With keys that start with a date, a poll needs one page for the current day instead of a walk of the bucket:

```bash
PREFIX="logs/$(date -u +%Y/%m/%d)/"
aws s3api list-objects-v2 --bucket logs --prefix "$PREFIX" --max-keys 1000 \
  --query 'Contents[].Key' --output text
```

**3. Carry a bookmark instead of rescanning.** Store the last key seen and pass `StartAfter` with the same prefix, so a quiet poll is still one request:

```bash
aws s3api list-objects-v2 --bucket logs --prefix "$PREFIX" \
  --start-after "$LAST_KEY" --max-keys 1000 --query 'Contents[].Key' --output text
```

**4. Replace the trigger when only new objects matter.** An S3 event notification sends a record when an object is created; no LIST is issued and nothing is polled. Keep the poll for jobs that must reconcile the whole bucket.

**5. Use S3 Inventory for inventory questions.** Point a daily inventory at a destination bucket and query it with Athena, priced at $0.0025 per million objects listed — 30 million object listings a month for a million-object bucket is $0.075, under a tenth of the poll. Accept the 48-hour first delivery and the eventual consistency.

**6. Re-measure after the change.** The step 1 hook should show one request per poll, or zero for event-driven work.

## How S3 Explorer fits

The per-request metrics dashboard counts the API calls a session generated — LIST, GET and the rest — computed locally in the app, so a browsing session shows how many LIST calls it took rather than leaving the number to the invoice. Multiple connection profiles let the same check run against two endpoints without rewriting the config. The request rates each provider charges for those calls are collected in [the S3 pricing comparison across AWS, R2, B2 and Wasabi](https://s3explorer.accessdevops.com/guides/s3-storage-pricing-comparison/?utm_source=blog&utm_medium=in_article&utm_campaign=request-charges-list-is-not-free).

## Checklist

- [ ] The polling script's list of `LIST` calls per run is measured with a request counter, not assumed.
- [ ] No poll walks a bucket of more than 100,000 keys without a date prefix.
- [ ] Keys are generated in a sortable order so `StartAfter` can work.
- [ ] The poll interval is justified against its monthly request count at $0.005 per 1,000.
- [ ] Work that only needs new objects uses event notifications, not polling.
- [ ] Inventory questions are answered from a daily S3 Inventory, priced and treated as eventual.
- [ ] Someone watches `Requests-Tier1` on the invoice, since LIST shares it with PUT.
- [ ] Console browsing is counted as LIST when estimating request volume.

## Sources

- [Amazon S3 pricing](https://aws.amazon.com/s3/pricing/): LIST charged at the S3 Standard PUT, COPY and POST rate; DELETE and CANCEL free; console browsing billed at the API rate.
- AWS S3 offer file, us-east-1, publication 2026-12-10, version `20261210175531`: `Requests-Tier1` $0.005 per 1,000 ("PUT, COPY, POST, or LIST requests"), `Requests-Tier2` $0.004 per 10,000, `Inventory-ObjectsListed` $0.0025 per million objects.
- [Amazon S3 Inventory](https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-inventory.html): daily or weekly reports, eventual consistency, first report up to 48 hours, does not use the List API.
- [Cloudflare R2 pricing](https://developers.cloudflare.com/r2/pricing/): `ListObjects` is a Class A operation, $4.50 per million, 1 million Class A requests free per month, usage rounded up to the next billing unit.
- Measured 18 December 2026 against SeaweedFS 4.50 with boto3 1.34.46: `scripts/list-poll-cost.py`. Page time is that host's; the request count is the transferable part.
