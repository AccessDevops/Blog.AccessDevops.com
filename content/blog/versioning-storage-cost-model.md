---
title: "50 saves of one file: what versioning really costs"
description: "Versioning stores a whole copy on every save, never a diff. Measured on two local S3 servers, then priced from the AWS offer file of 25 November 2026."
date: 2026-12-11
author: "Clement Baranger"
tags: ["s3", "versioning", "cost"]
guide: s3-storage-pricing-comparison
related: [incomplete-multipart-storage-leak, delete-markers-204-does-nothing]
---

A reporting job rewrites the same 1 GiB PDF every morning. Someone turns on versioning to protect it, which is the right call. Eighteen months later the storage line for that bucket is 300 GiB and nobody can explain where it came from: the bucket holds four files, and the largest of them, as every listing agrees, is 1 GiB. Versioning does not keep the change. It keeps the file.

## The short version

- With versioning on, every save stores the entire file under a new version ID and leaves the previous copy in place. Fifty saves of a 1 GiB file is 50 GiB stored, not 1 GiB plus a few edited bytes.
- AWS documents this in one sentence: "Each version of an object is the entire object; it is not just a diff from the previous version. Thus, if you have three versions of an object stored, you are charged for three objects."
- Measured on a local S3 server: a 1,048,576-byte object written 50 times with 8 bytes changed each time became 50 versions totalling 52,428,800 bytes, while `ListObjectsV2` still showed one key of 1,048,576 bytes — the 50× gap is invisible to every file browser.
- At the us-east-1 price published 25 November 2026 ($0.023 per GB-month for the first 50 TB), fifty 1 GiB versions cost $1.15 a month. A file edited daily for a year ends the year at 365 GiB, $8.40 a month, and about $50 of storage spent getting there.
- The remedy is a `NoncurrentVersionExpiration` rule, not switching versioning off: with thirty days of noncurrent versions kept, the same file settles at about 31 GiB, $0.71 a month.

## What actually happens

An object in S3 is immutable. There is no patch operation, no in-place edit, no file handle you can seek into: a write replaces the whole object, and versioning keeps the object it replaced. The replaced version is marked noncurrent and stays in the bucket, addressable by its version ID, until something deletes it. Nothing else changed. The bucket now contains a chain of complete copies of a file that only ever differed at the margins.

The [S3 Versioning documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html) states the billing consequence without hedging, and the billing reports page repeats it: if versioning is enabled, you are charged for each version retained. What it does not say — because it is not true — is that the service is clever about identical bytes. It does not dedupe. To check that rather than assume it, I ran the same write loop against two local S3 implementations and asked them what they had stored.

```bash
python3 scripts/versioning-cost-probe.py --endpoint http://127.0.0.1:18333 \
  --bucket vcprobe --key reports/quarterly.pdf --edits 50 --size 1MiB \
  --mutate --data-dir /path/to/server/data
```

The payload is one mebibyte, and `--mutate` changes the last eight bytes on every write, which is what a real edit looks like: the first 1,048,568 bytes are identical every time.

```text
version id                         size  etag
670fd1934c37f8c591581c5600      1048576  a945431fca6074d7c4e6742424df538b
670fd1934eb63870c7b96c5f03      1048576  b8ee5685663c9454b16ffd402123a610
... 47 more
total                          52428800  50 versions, 50 distinct ETags
ListObjectsV2                    1048576  1 key(s) — what a file list shows
```

Fifty versions, 52,428,800 bytes of billed storage, and the on-disk growth of the server's data directory confirms it: 118,088,017 bytes before the loop, 170,624,340 after, a delta of 52,536,323 bytes — the 52.4 MB of objects plus 0.2 % of index and metadata. A second run with the payload left byte-identical produced 50 versions, **one** distinct ETag, and the same 52,428,800 bytes. Even when the content never changes at all, nothing collapses the copies. Versioning is not a diff engine, and it does not pretend to be one.

![Diagram: fifty saves of one 1 MiB object become fifty complete copies in the bucket, totalling 52,428,800 bytes, while ListObjectsV2 still reports a single key of 1,048,576 bytes](/diagrams/versioning-storage-cost-model.svg)

The version count is not the line item anyone looks at. The line item is bytes, and bytes are what a file listing hides: `ListObjectsV2`, `aws s3 ls`, a desktop browser, Finder through a mounted drive — all of them show the current version and nothing else. This is the same invisibility that makes [unfinished multipart uploads](/blog/incomplete-multipart-storage-leak) expensive, with one difference: an abandoned upload is a mistake to clean up, while these versions are the intended behaviour of a switch somebody turned on to protect data.

## Where it bites

**The lifecycle rule that expires only the current version.** `Expiration` in a versioning-enabled bucket does not delete anything: it writes a delete marker and leaves the replaced version noncurrent, which [the delete markers of a versioned bucket](/blog/delete-markers-204-does-nothing) already covered. So a bucket that gains a version per save and a rule that only expires current versions does not shrink — it grows and gains markers. The action that removes noncurrent versions is `NoncurrentVersionExpiration`, and it is a separate element nobody adds unless they read the lifecycle page twice.

**The rule AWS refuses and the compatible store accepts.** `NoncurrentVersionExpiration` takes `NoncurrentDays` and, optionally, `NewerNoncurrentVersions` (1 to 100) — the number of newer noncurrent versions that must exist before older ones expire. AWS requires a `Filter` element when you use that second value: without one it generates an `InvalidRequest` error. I asked two local servers for the same configuration:

| step | SeaweedFS 4.50 | moto 5.2.7 | what AWS documents |
| --- | --- | --- | --- |
| 50 PUTs, 8 bytes changed each time | 50 versions, 52,428,800 bytes | 50 versions, 52,428,800 bytes | one version per write, each billed whole |
| distinct ETags in those 50 versions | 50 | 50 | a new version ID per `PUT` |
| `ListObjectsV2` on the key | 1 key, 1,048,576 bytes | 1 key, 1,048,576 bytes | current version only |
| `NoncurrentDays` + `NewerNoncurrentVersions`, with `Filter` | `200 OK` | `200 OK` | accepted |
| the same rule without `Filter` | `200 OK` | `400 MalformedXML` | `InvalidRequest` |

The last row is the one that costs money. A rule that AWS would reject is stored happily by one server, and the operator believes retention is configured. Whether that server then applies the rule correctly is a second question, and not one a status code answers.

**Suspending is not stopping.** Versioning can never be switched off on a bucket, only suspended, and suspending does not touch the versions already stored. New writes get the `null` version ID, which overwrites any previous null version in place, so the bucket's growth flattens while the backlog stays exactly where it was.

**Small versions in an infrequent-access class.** Moving noncurrent versions to Standard-IA to save money reads as sensible — $0.0125 against $0.023 per GB-month in us-east-1. Standard-IA bills every object of less than 128 KB as if it were 128 KB, and the offer file carries separate small-object line items for exactly this case. Fifty versions of a 4 KB config file are then billed as 6,250 KB rather than 200 KB, which is thirty-two times the bytes that exist. Move large objects, leave the small ones.

## Doing it right

**1. Measure the bucket before changing anything.** The probe above works against any S3-compatible endpoint; point it at a prefix, or count versions directly:

```bash
aws s3api list-object-versions --bucket reports-prod --prefix invoices/ \
  --query 'Versions[?!IsLatest].[Size,Key]' --output text \
  | awk '{bytes+=$1; n++} END {printf "%d noncurrent versions, %.1f GiB\n", n, bytes/1073741824}'
```

**2. Decide the number of copies, not the number of days.** "Keep 30 days" and "keep three versions" are different questions, and a file saved hourly with a 30-day rule keeps 720 copies. `NewerNoncurrentVersions` is the one that answers "how many", and it needs `NoncurrentDays` beside it — the rule fires only when both thresholds are exceeded.

**3. Write the rule with a filter, and apply it to current versions too.**

```bash
aws s3api put-bucket-lifecycle-configuration --bucket reports-prod \
  --lifecycle-configuration file://lifecycle.json
```

```json
{
  "Rules": [
    {
      "ID": "versions-30d-keep-3",
      "Status": "Enabled",
      "Filter": { "Prefix": "invoices/" },
      "NoncurrentVersionExpiration": { "NoncurrentDays": 30, "NewerNoncurrentVersions": 3 },
      "Expiration": { "ExpiredObjectDeleteMarker": true }
    }
  ]
}
```

`ExpiredObjectDeleteMarker` removes markers that no longer hide anything; without it the markers themselves accumulate, cheaply but forever.

**4. Expect the change to be asynchronous.** Lifecycle runs on its own schedule and expires at day granularity; a rule added today will not reclaim yesterday's versions before tomorrow. Do not replace the rule the next morning because the number did not move overnight — you will cancel the one that was about to fire.

**5. Re-read the bill in thirty days, per prefix.** The storage line is not broken down by version, so the only feedback loop is a version listing compared against the previous run. Noncurrent bytes flat month over month mean the rule fires; climbing linearly means the rule is stored, not applied.

## How S3 Explorer fits

The version chain is not something a listing can show you, which is why the desktop client puts it on the object rather than on the folder: select an object, open the **Versions** tab, and every version appears with its size, its date and its ID — the exact numbers the storage line is built from. When the bucket is on R2, B2 or Wasabi instead of AWS, the same tab tells you what the multiplication is really being applied to, and [the S3 pricing comparison that puts AWS, R2, B2 and Wasabi side by side](https://s3explorer.accessdevops.com/guides/s3-storage-pricing-comparison/?utm_source=blog&utm_medium=in_article&utm_campaign=versioning-storage-cost-model) gives the per-gigabyte rate to multiply by.

## Checklist

- [ ] Every versioned bucket you own has a `NoncurrentVersionExpiration` action, not only `Expiration`.
- [ ] Each such rule carries a `Filter` element, even an empty prefix.
- [ ] `NoncurrentDays` and `NewerNoncurrentVersions` are both set deliberately, and you can say which files each number protects.
- [ ] `ExpiredObjectDeleteMarker` is enabled on buckets that delete keys routinely.
- [ ] Noncurrent bytes per prefix have been measured once, and the same measurement is scheduled for thirty days later.
- [ ] Small-object prefixes (configs, lock files, manifests) are not transitioned to Standard-IA for the sake of their versions.
- [ ] Anyone who can call `PutBucketVersioning` knows that the switch is one-way.
