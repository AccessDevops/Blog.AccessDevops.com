---
title: "Glacier Instant, Flexible, Deep: the bill nobody models"
description: "One 10 TB restore priced from the AWS offer file: per-GB retrieval fees, the temporary copy that keeps billing, and why Deep Archive is the dearer read."
date: 2026-12-14
author: "Clement Baranger"
tags: ["s3", "archive", "glacier", "cost-optimisation"]
guide: s3-storage-pricing-comparison
related: [intelligent-tiering-128kb-rule, s3-total-cost-of-ownership]
---

A compliance officer asks for six years of backups. Ten terabytes have sat in Glacier Deep Archive since 2021 and the storage line has read $10 a month ever since — low enough that nobody has opened the invoice detail in years. An engineer issues the restore, the data arrives, the ticket closes. The next invoice carries a line that appears nowhere in the plan: a copy of the archive, billed at the S3 Standard rate, priced by the day.

The archive is not the expensive part. Reading it is.

## The short version

- A restore does not move the object out of the archive. It creates a temporary copy beside it, billed as ordinary storage for the number of days you asked for, while the archived object keeps billing at its own rate.
- On a 10 TB archive, a copy kept seven days costs **$53.67**. The same 10 TB in Glacier Flexible Retrieval costs $36.00 to store for a month — the copy alone is worth more than six weeks of the archive.
- The retrieval fee is charged per gigabyte and differs twelvefold by class: $0.03/GB reading Glacier Instant Retrieval, $0.01/GB standard from Glacier Flexible Retrieval, $0.0025/GB bulk from Deep Archive, and nothing at all for Glacier Flexible Retrieval in bulk.
- Deep Archive is the cheapest place to store and **not** the cheapest place to read: the same 10 TB costs $78.67 to restore from Deep Archive in bulk against $53.67 from Glacier Flexible Retrieval, and $254.17 against $154.17 if you take the standard tier on both.
- Every figure below is read from the AWS price list for us-east-1 published 10 December 2026 by `scripts/glacier-restore-cost.py`, which takes the size, the object count and the retention days as arguments.

## What actually happens

The three archive classes behave differently at read time. **Glacier Instant Retrieval** is not archived: a `GET` returns the object in milliseconds and the retrieval fee is charged per gigabyte read, with no restore step. **Glacier Flexible Retrieval** and **Glacier Deep Archive** are archived: `GET` answers `403 InvalidObjectState` until you send a `RestoreObject` request naming a number of days and a retrieval tier, and then you wait.

The [restore guide](https://docs.aws.amazon.com/AmazonS3/latest/userguide/restoring-objects.html) contains the sentence that decides the invoice: "you pay for both the archived object and the copy that you restored temporarily", the copy being "charged at the S3 Standard storage rate for a duration of time you choose". Nothing about that is hidden; it is not in the sentence anyone reads when they turn on a lifecycle rule.

Three details make the copy bigger than people expect. The duration counts from the moment the restore *completes*, rounded up to the next midnight UTC, so a seven-day restore issued on a Monday can run into eight days of billing. Extending the period re-starts the clock from the request. And the storage class never changes: `HEAD` keeps answering `GLACIER` while the copy is readable, which is why a bucket browser shows the archive and no copy at all.

To stop guessing, the model below reads the four rates that matter out of the published offer file and multiplies. Nothing is typed in by hand except the two numbers AWS states in prose rather than in the machine-readable file, and the script names its source for those:

```bash
python3 scripts/glacier-restore-cost.py --size 10000 --objects 10000 --days 7
```

```text
price list     us-east-1, published 2026-12-10
archive        10,000 GB in 10,000 objects (1 GB each), restored once for 7 days

rates          Standard storage        $0.0230/GB-mo
               GIR storage             $0.0040/GB-mo   retrieval $0.030/GB
               GFR storage             $0.0036/GB-mo   standard $0.010/GB  bulk $0.0000/GB  expedited $0.030/GB
               GDA storage             $0.00099/GB-mo  standard $0.020/GB  bulk $0.0025/GB
               restore requests        standard $0.050/1,000  bulk $0.000/1,000  expedited $0.01 each

class           storage/mo  retrieval  requests  restored copy  restore event  x storage/mo
--------------------------------------------------------------------------------------------
S3 Standard         230.00       0.00      0.50           0.00           0.50          0.0x
GIR                  40.00     300.00      0.00           0.00         300.10          7.5x
GFR standard         36.00     100.00      0.50          53.67         154.17          4.3x
GFR bulk             36.00       0.00      0.00          53.67          53.67          1.5x
GFR expedited        36.00     300.00    100.00          53.67         453.67         12.6x
GDA standard          9.90     200.00      0.50          53.67         254.17         25.7x
GDA bulk              9.90      25.00      0.00          53.67          78.67          7.9x
--------------------------------------------------------------------------------------------
the restored copy is billed at the S3 Standard rate the pricing page names,
for the number of days the restore asks for, and the archive keeps billing.

```

The ordering is the finding. Glacier Instant Retrieval has the smallest wait and the largest read: 7.5 months of its own storage for one full pass, because $0.03/GB applies to every byte you touch. Deep Archive saves $26.10 a month against Glacier Flexible Retrieval on this archive and then hands back a restore that costs $25 more, so it only wins when the data is read less than once a month — which is the recommendation in AWS's own [storage class comparison](https://docs.aws.amazon.com/AmazonS3/latest/userguide/glacier-storage-classes.html), now with a number attached.

![Bar chart: one 10 TB restore kept seven days costs $300.10 from Glacier Instant Retrieval, $154.17 from Glacier Flexible Retrieval standard, $53.67 in bulk, $254.17 from Deep Archive standard and $78.67 in bulk; the restored copy segment is $53.67 in every archived class while the archive itself costs $36.00 or $9.90 a month](/diagrams/glacier-tiers-retrieval-bill.svg)

## Where it bites

**The tier you did not name is Standard.** The API reference is explicit: Standard "is the default option for retrieval requests that do not specify the retrieval option". On Deep Archive that default is $0.02/GB, eight times the bulk rate, and it is what every script produces when it sends `{"Days":7}` and nothing else. The same request with `{"GlacierJobParameters":{"Tier":"Bulk"}}` costs $25 instead of $200 on 10 TB — and finishes in 48 hours instead of 12, which is the whole trade.

**The 5 % free allowance belongs to a different service.** Older posts repeat it as if it applied to any archive: retrieve up to 5 % of stored data per month for free, prorated daily. It came with the direct Glacier vault API and its data retrieval policies, and the announcement says so plainly: those policies "only govern retrieval requests issued directly against the Glacier service (on Glacier vaults) and do not govern Amazon S3 restore requests on data archived in the Glacier storage class via Amazon S3 lifecycle management" ([AWS News Blog, 2014](https://aws.amazon.com/blogs/aws/data-retrieval-policies-audit-logging-glacier/)). There is no free allowance on an S3 restore. Bulk from Glacier Flexible Retrieval is free because the price list says $0.00 per GB, not because a percentage was consumed first.

**Requests stop being noise at object counts.** Ten thousand 1 GB objects cost 50 cents in restore requests, which is nothing. Ten million 1 MB objects holding the same 10 TB cost $500 on the standard tier, and the same restore in expedited at $0.01 per request costs $100,534. Bulk requests are $0.00 per 1,000. Archiving small objects turns a per-gigabyte decision into a per-object one.

**The 40 KB of metadata you are also paying for.** Every archived object in Glacier Flexible Retrieval or Deep Archive carries 40 KB of metadata: 32 KB at the class rate, 8 KB at the S3 Standard rate. On 1 GB objects that is 0.004 % of the payload and irrelevant; on 1 MB objects it is 4 %, and because the 8 KB slice is billed at 23 times the Deep Archive rate it adds **21.8 %** to the storage line — $12.06 a month instead of $9.90 for the same 10 TB. This is a different tax from the 128 KB minimum billable size that [Standard-IA and Glacier Instant Retrieval charge on small objects](/blog/intelligent-tiering-128kb-rule): that one inflates the bytes, this one is billed beside them.

```bash
python3 scripts/glacier-restore-cost.py --size 10000 --objects 10000000 --days 30
```

```text
metadata tax    per object   on this archive   data bill    on top
------------------------------------------------------------------
GFR              4.000%            2.99$     36.00$     8.3%
GDA              4.000%            2.16$      9.90$    21.8%
------------------------------------------------------------------
32 KB at the class rate plus 8 KB at the S3 Standard rate, per archived object.
objects here are 1.00 MB, so 40 KB is 4.000% of the payload — and the 8 KB slice is billed
at 23x the Deep Archive rate.
```

**The clock you cannot see.** Deleting or transitioning an archived object before 90 days in Glacier Instant Retrieval or Glacier Flexible Retrieval, or 180 in Deep Archive, bills the remaining days anyway. Moving back to S3 Standard to dodge restore fees therefore costs an early-exit charge plus the storage you were escaping: the object's age matters more than the class you picked.

**Scale is throttled, not queued politely.** Restore requests are accepted at 1,000 per second per account and rejected with `ThrottlingException` above that; a large dataset moves at 1–2 PB per day, and an object over 5 TB restores at up to 300 MB/s, so 50 TB takes 48 hours whatever tier you bought.

## Doing it right

**1. Price the restore before you issue it.** The script above takes the three numbers that matter; run it with the real prefix size and object count, in the region you actually use.

```bash
aws s3 ls --summarize --human-readable --recursive s3://backups-prod/2021/ | tail -2
python3 scripts/glacier-restore-cost.py --size 10000 --objects 10000 --days 7
```

**2. Name the tier on every request, in the code that sends it.** Not in a runbook: in the client library, where the default cannot creep back in.

```bash
aws s3api restore-object --bucket backups-prod --key dumps/2021-06.tar.gz \
  --restore-request '{"Days":3,"GlacierJobParameters":{"Tier":"Bulk"}}'
```

**3. Restore days, not months.** The copy is billed per day at the S3 Standard rate. Three days copies a prefix out; a thirty-day window inherited from a template is the whole archive billed twice. If the window runs out mid-job, re-issue the request: a second restore on an already restored object is billed as a `GET`.

**4. Restore objects, not prefixes, when the ask is a file.** `RestoreObject` takes a version ID, so a request for one document does not need the generation around it. Batch Operations restores a list of keys in one job and is the documented way through millions of objects without tripping the 1,000-per-second limit.

**5. Check the minimum-duration date before any transition.** Query the object age against the 90 or 180 day floor; a lifecycle rule that transitions out on day 60 pays for the other 120 days anyway.

```bash
aws s3api head-object --bucket backups-prod --key dumps/2021-06.tar.gz \
  --query '{class:StorageClass, since:LastModified, restore:Restore}'
```

**6. Keep the manifest where it is cheap.** A few hundred MB of index in S3 Standard answers "what is in this archive" in a second instead of 48 hours at the price of the whole bucket. When the wider bill is the question, [the eight-provider cost model](/blog/s3-total-cost-of-ownership) puts storage, egress and requests in one formula.

## How S3 Explorer fits

A restore is aimed at one object version, and the version is what people get wrong: restoring the current version when the archived copy is an older generation answers the audit with the wrong bytes. Select the object, open the **Versions** tab, and every version appears with its size and its date, so the ID you paste into `s3api restore-object --version-id` comes from the object rather than from memory. The bucket listing beside it gives the sizes the arithmetic needs, and [the S3 pricing comparison that puts AWS, R2, B2 and Wasabi side by side](https://s3explorer.accessdevops.com/guides/s3-storage-pricing-comparison/?utm_source=blog&utm_medium=in_article&utm_campaign=glacier-tiers-retrieval-bill) carries the per-gigabyte rates for the providers the archive is not stored on.

## Checklist

- [ ] You can state the storage cost of the archive per month, and the cost of one full restore, without opening the console.
- [ ] Every `RestoreObject` call in your code names a tier explicitly; no request relies on the Standard default.
- [ ] The restore `Days` value is the number of days you need the copy, not the number of days the job might take.
- [ ] Retrieve requests are sent in bulk from Glacier Flexible Retrieval unless 5–12 hours is too slow for the business.
- [ ] The object count of the archive is known, because it decides whether request fees are 50 cents or $500.
- [ ] Nothing leaves the archive before its 90 or 180 day minimum duration has elapsed.
- [ ] No runbook quotes the 5 % free retrieval allowance, because that allowance does not apply to S3 restore requests.
- [ ] Someone has read the restore line on a real invoice once, and compared it with the model.
