---
title: "Early deletion fees: the 30/90/180-day minimums in numbers"
description: "What S3 charges when an object leaves a storage class before its 30, 90 or 180 day minimum, priced from the AWS offer file with the break-even day per class."
date: 2026-12-16
author: "Clement Baranger"
tags: ["s3", "archive", "cost"]
guide: s3-storage-pricing-comparison
related: [glacier-tiers-retrieval-bill, intelligent-tiering-128kb-rule]
---

A lifecycle rule on a build-artifact bucket reads "transition to Standard-IA after 0 days, expire after 14 days". It looks thrifty: two weeks of files, half the storage rate. The first invoice under the rule carries a line nobody planned for, `EarlyDelete-SIA`, and the prefix that was supposed to cost $5.50 cost $12.80. Nothing failed: the class has a floor, thirty days of storage billed whether the object was there for two or for thirty. The same floor exists under a different number in every class AWS sells — ninety days for both Glacier retrieval classes, a hundred and eighty for Deep Archive.

## The short version

- Several S3 storage classes charge a minimum number of days whether or not you keep the data: 30 days in Standard-IA and One Zone-IA, 90 in both Glacier retrieval classes, 180 in Deep Archive.
- Delete, overwrite or move an object before that minimum and a separate charge appears for the days that remain, at the class's own per-gigabyte rate.
- On 1 TiB deleted on day 7, **every** class costs more than leaving the same 1 TiB in S3 Standard: $12.80 in Standard-IA against $5.50, $12.29 in Glacier Instant Retrieval, $6.08 in Deep Archive.
- The day a class stops being dearer than staying in Standard is short: 16.3 days for Standard-IA, 15.7 for Glacier Instant Retrieval, 14.1 for Glacier Flexible Retrieval, and only 7.7 for Deep Archive. Anything deleted earlier than that should not have left Standard at all.
- Every figure below is read from the AWS price list for us-east-1 published 10 December 2026 by `scripts/early-delete-model.py`, which takes the size, the object count and the day of deletion.

## What actually happens

The rule is stated twice. The class comparison gives a "Min storage duration" column: 30 days for S3 Standard-IA and One Zone-IA, 90 for Glacier Instant Retrieval and Glacier Flexible Retrieval, 180 for Glacier Deep Archive, none for S3 Standard or Intelligent-Tiering ([AWS storage class comparison](https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-class-intro.html)). The pricing page spells out the arithmetic: objects "deleted, overwritten, or transitioned to a different storage class before 30 days will incur the normal storage usage charge plus a pro-rated charge for the remainder of the 30-day minimum" ([Amazon S3 pricing](https://aws.amazon.com/s3/pricing/)).

The charge is not a penalty or a flat fee. It is the class rate multiplied by the days you did not use. The offer file gives it its own usage type, and each of those carries exactly the rate of the class it belongs to. That equality is the first thing the model checks, because it turns the whole question into one multiplication:

```text
early-delete usage type checked against the class storage rate:
  S3 Standard-IA               storage $0.01250/GB-mo  early-delete $0.01250/GB-mo  same rate
  S3 One Zone-IA               storage $0.01000/GB-mo  early-delete $0.01000/GB-mo  same rate
  Glacier Instant Retrieval    storage $0.00400/GB-mo  early-delete $0.00400/GB-mo  same rate
  Glacier Flexible Retrieval   storage $0.00360/GB-mo  early-delete $0.00360/GB-mo  same rate
  Glacier Deep Archive         storage $0.00099/GB-mo  early-delete $0.00099/GB-mo  same rate
```

So an object deleted on day 7 of a 30-day minimum is billed 23 more days at $0.0125 per GB-month. On 1,024 GB that is $9.81 on top of the seven days consumed, and the two together come to the price of a full month in the class: $12.80. The clock belongs to the object.

![Bar chart: a 1 TiB object deleted on day 7 is billed 30 days in Standard-IA at $12.80, 30 days in One Zone-IA at $10.24, 90 days in Glacier Instant Retrieval at $12.29, 90 days in Glacier Flexible Retrieval at $11.06 and 180 days in Deep Archive at $6.08, against $5.50 for keeping it in S3 Standard; a second panel marks the break-even day per class: 16.3, 13.0, 15.7, 14.1 and 7.7](/diagrams/early-deletion-minimum-durations.svg)

Two mechanics decide when the clock starts. For a lifecycle transition to Glacier Flexible Retrieval or Deep Archive, AWS bills at the destination rate "starting from the date the lifecycle rule is satisfied, even if the physical transition has not yet occurred", and the 90- or 180-day minimum starts on that date too ([transitioning objects](https://docs.aws.amazon.com/AmazonS3/latest/userguide/lifecycle-transition-general-considerations.html)); Intelligent-Tiering is the exception, billed after the physical transition. The second is the word "overwritten": replacing an object in Standard-IA before day 30 pays the old object's remaining days and starts a fresh minimum on the new one, so a job that rewrites the same key nightly pays the minimum continuously.

Run the model with the real size and the day you actually expect to delete:

```bash
python3 scripts/early-delete-model.py --size 1024 --days 7
```

```text
price list    us-east-1, published 2026-12-10
workload      1,024 GB in 1,024 objects transitioned out of S3 Standard,
              deleted or overwritten on day 7
              S3 Standard storage $0.0230/GB-mo, S3 Standard-IA $0.0125/GB-mo

| class | $/GB-mo | min days | billed days | class cost | S3 Standard 7d | difference |
| --- | --- | --- | --- | --- | --- | --- |
| S3 Standard-IA | 0.01250 | 30 | 30 | $12.80 | $5.50 | +7.30 |
| S3 One Zone-IA | 0.01000 | 30 | 30 | $10.24 | $5.50 | +4.74 |
| Glacier Instant Retrieval | 0.00400 | 90 | 90 | $12.29 | $5.50 | +6.79 |
| Glacier Flexible Retrieval | 0.00360 | 90 | 90 | $11.06 | $5.50 | +5.56 |
| Glacier Deep Archive | 0.00099 | 180 | 180 | $6.08 | $5.50 | +0.59 |

transition requests (one per object) and the day the class stops being dearer than Standard:
  S3 Standard-IA               requests $0.01   break-even day 16.3   days paid for nothing on day 7: 23
  S3 One Zone-IA               requests $0.01   break-even day 13.0   days paid for nothing on day 7: 23
  Glacier Instant Retrieval    requests $0.02   break-even day 15.7   days paid for nothing on day 7: 83
  Glacier Flexible Retrieval   requests $0.03   break-even day 14.1   days paid for nothing on day 7: 83
  Glacier Deep Archive         requests $0.05   break-even day  7.7   days paid for nothing on day 7: 173

the early-delete line itself, when the object is deleted on the day given:
  S3 Standard-IA                23 remaining days -> $9.81 on 1,024 GB
  S3 One Zone-IA                23 remaining days -> $7.85 on 1,024 GB
  Glacier Instant Retrieval     83 remaining days -> $11.33 on 1,024 GB
  Glacier Flexible Retrieval    83 remaining days -> $10.20 on 1,024 GB
  Glacier Deep Archive         173 remaining days -> $5.85 on 1,024 GB
```

## Where it bites

**The break-even day is much shorter than the minimum.** That count is `minimum days × class rate ÷ Standard rate`, and it ignores transition requests, so the real figure is a day or two later for small objects. Standard-IA sits at day 16.3: delete a build artifact on day 12 and the "cheap" class cost more than Standard would have.

**Deep Archive punishes the shortest experiments hardest.** Its break-even sits at 7.7 days, the lowest of any class: 180 days at $0.00099 per GB-month is six months of billing, $0.00594 per GB, which is about what seven and a half days in S3 Standard costs at $0.023 per GB-month ($0.00537). A one-week scratch copy moved to Deep Archive therefore costs about a tenth more than keeping it in Standard for that week. On the 1 TiB workload above, 173 of the 180 billed days were paid for nothing.

**A lifecycle chain that AWS refuses, and one it accepts and bills.** A single rule cannot transition Glacier Instant Retrieval at day 4 and Deep Archive at day 20: the second transition must land at least 94 days in ([transition rules](https://docs.aws.amazon.com/AmazonS3/latest/userguide/lifecycle-transition-general-considerations.html)). Two separate rules are accepted, and the documentation says what they cost — "you pay the minimum duration storage charges": the remaining 86 days of the first class, then a 180-day clock.

**Small objects pay the minimum on the minimum size.** Standard-IA, One Zone-IA and Glacier Instant Retrieval bill objects under 128 KB as if they were 128 KB — the crossover explained in [the 128 KB rule that decides transitions and bills](/blog/intelligent-tiering-128kb-rule). The offer file carries matching `EarlyDelete-SIA-SmObjects` and `EarlyDelete-GIR-SmObjects` usage types at the same rates, so the 128 KB floor reaches this charge too.

**Intelligent-Tiering: the FAQ and the offer file disagree.** The [S3 FAQ](https://aws.amazon.com/s3/faqs/) answers "Is there a minimum duration for S3 Intelligent-Tiering?" with "No. The S3 Intelligent-Tiering storage class has no minimum storage duration", and the comparison table lists None. The offer file of 10 December 2026 nevertheless carries `EarlyDelete-INT` at $0.023 per GB-month for objects "deleted or overwritten before 30 days in Intelligent-Tiering" — the Frequent Access rate. Churn objects in that class and grep your own usage types for `EarlyDelete-`; the invoice will settle which source is billing.

**The restore bill is a different floor.** An early-delete charge is what you pay for leaving too soon; a restore is what you pay for reading an archive at all, and it bills a temporary copy at S3 Standard rates for as many days as you request ([the 10 TB restore, priced](/blog/glacier-tiers-retrieval-bill)). Teams that move everything to Deep Archive to save $26 a month often meet both, a month apart.

## Doing it right

**1. Price the minimum before writing the rule.** Run the model with the prefix's real size, its object count and the day the data will actually be deleted, not the day the policy promises.

```bash
aws s3 ls --summarize --human-readable --recursive s3://ci-artifacts/ | tail -2
python3 scripts/early-delete-model.py --size 1024 --objects 1024 --days 14
```

**2. Keep anything with a lifetime under the break-even day in S3 Standard.** There an expiry rule costs $0.023 per GB-month and stops; the same prefix in Standard-IA costs $0.0125 for a full thirty days regardless, a saving only if the objects genuinely reach day 30.

**3. Never let an expiry land inside the minimum.** A rule that transitions at day 0 and expires at day 14 pays 16 days it never stored. Set the expiration at least the class minimum after the transition day; a chained transition counts as 4 + 90 days before Deep Archive can fall.

**4. Find what is inside its minimum before a bulk delete.** Storage class and age show which objects will be billed for days they will not exist:

```bash
aws s3api list-objects-v2 --bucket ci-artifacts \
  --query 'Contents[?StorageClass==`STANDARD_IA`].{key:Key, at:LastModified}' --output json \
| jq -r --argjson now "$(date +%s)" \
  '.[] | select(($now - ((.at[0:19] + "Z") | fromdateiso8601)) < 2592000) | .key'
```

The `2592000` is 30 days in seconds; for a Glacier class use 7776000 (90 days) and swap the filter to `GLACIER_IR`, `GLACIER` or `DEEP_ARCHIVE`.

**5. Look at the usage types on the invoice.** The early-delete line has its own name, so Cost Explorer can isolate it from the storage it belongs to:

```bash
aws ce get-cost-and-usage --time-period Start=2026-11-01,End=2026-12-01 \
  --granularity MONTHLY --metrics UnblendedCost \
  --group-by Type=DIMENSION,Key=USAGE_TYPE \
  --filter '{"Dimensions":{"Key":"USAGE_TYPE","Values":["EarlyDelete-SIA","EarlyDelete-ZIA","EarlyDelete-GIR","EarlyDelete-ByteHrs"]}}'
```

**6. Fix the rule, not the invoice.** A non-zero early-delete line on a prefix with 14-day retention is a lifecycle design error: move the expiry past the minimum, or keep the prefix in Standard.

## How S3 Explorer fits

Before a prefix is emptied, S3 Explorer shows what the deletion will hit: the file listing carries each object's size and date, and the **Versions** tab lists every version with its own timestamp, so the version that started a 30-day clock is visible rather than inferred from the key's last write. The per-class rates and the minimums attached to them are collected in [the S3 pricing comparison, including the minimums that change the bill](https://s3explorer.accessdevops.com/guides/s3-storage-pricing-comparison/?utm_source=blog&utm_medium=in_article&utm_campaign=early-deletion-minimum-durations).

## Checklist

- [ ] Every lifecycle expiry falls at least the class minimum after its transition day.
- [ ] No prefix with a lifetime under 16 days transitions to Standard-IA; none under 8 days transitions at all.
- [ ] Any transition chain respects 4 + 90 days before a Glacier class hands over to Deep Archive.
- [ ] Someone has run `early-delete-model.py` with the real prefix size and the real deletion day.
- [ ] Cost Explorer has been grouped by usage type once, and `EarlyDelete-SIA` is either zero or explained.
- [ ] Bulk deletes are checked against `LastModified` before they run, not after the invoice arrives.
- [ ] Nightly-overwritten keys are not in a class that carries a minimum duration.
