---
title: "Re-enabling versioning leaves a null version behind"
description: "Suspending versioning sends every write into one null slot. Re-enabling leaves that slot behind, unprotected and billed. What it holds, and how to remove it."
date: 2026-12-09
author: "Clement Baranger"
tags: ["s3", "versioning", "troubleshooting"]
guide: provider-aws
related: [delete-markers-204-does-nothing, incomplete-multipart-storage-leak]
---

A team suspends versioning for a quarter because version sprawl has doubled the storage bill. They write 40 TB through the window, re-enable versioning in the spring, and tick the problem off. Nine months later a cleanup job runs `aws s3 rm --recursive` on a prefix that is, in their words, protected by versioning. Nothing in the console warned them: every one of those 40 TB was written to a single slot named `null`, and that slot is not a version you can restore. The delete returned `204`, wrote a marker, and the bytes behind it were already gone before the marker existed.

## The short version

- Every object has a version ID, whether or not versioning is enabled. When it is not enabled, that ID is the literal string `null` — not an empty value, not a missing one.
- While versioning is suspended, every `PUT`, `POST` and `CopyObject` writes into that same `null` slot. A second write to the same key replaces the first one, with no marker, no new version and no record that anything was lost.
- A plain `DELETE` while suspended removes the `null` version and leaves a delete marker in its place. AWS says it in one line: "you'll lose the content for the null version when a delete marker replaces it".
- Re-enabling versioning does not repair the slot. The `null` version stays as a noncurrent version, billed as a whole object: one 5 MiB key measured 17,825,792 bytes across three versions, 3.4 times the bytes the application thinks it stores.
- At us-east-1 prices from the 25 November 2026 price list ($0.023 per GB-month), 100,000 keys carrying a 7 MiB null residue is 683.6 GiB and $15.72 a month — for data nobody meant to keep, and cannot tell apart from data they meant to keep.

## What actually happens

Version ID assignment is the whole story. AWS documents three bucket states — unversioned, enabled, suspended — and a bucket only moves forward: once enabled it never returns to unversioned. In the unversioned state, "Amazon S3 sets the value of the version ID to `null`". That covers every object written before versioning was ever turned on: they keep the `null` ID, unchanged, when you enable it.

Suspending is the dangerous middle state, because it looks like "versioning off" while behaving like "versioning on, with one slot". The documentation for a suspended bucket is explicit: S3 "automatically adds a `null` version ID to every subsequent object stored thereafter (using `PUT`, `POST`, or `CopyObject`)", and "if a null version is already in the bucket and you add another object with the same key, the added object overwrites the original null version". Not a second version. A replacement.

![Three states of one key across a versioning-suspended window, with the null version highlighted as a single replaceable slot, and the three requests that destroy it](/diagrams/re-enable-versioning-null-trap.svg)

That is measurable in ten seconds against any S3-compatible server. The probe in this repository writes a 5 MiB object with versioning on, suspends, writes 3 MiB, writes 7 MiB to the same key, re-enables, writes 5 MiB again:

```bash
python3 scripts/null-version-probe.py --endpoint http://127.0.0.1:18333 --bucket nvprobe
```

Against SeaweedFS 4.50 on 9 December 2026 it reported one version after the first write, then — after two writes inside the window — two versions, 12,582,912 bytes: the 5 MiB original and a single `null` entry holding 7 MiB. The 3 MiB write is not a version, is not a marker, and left no row anywhere. It was replaced in place, exactly as documented.

Re-enabling changes nothing about what already happened. The next write gets a real, unique version ID, the `null` entry becomes noncurrent, and the key ends up holding 17,825,792 bytes across three versions. `GET ?versionId=null` still answers `200`: the slot is addressable, but only by that literal string.

## Where it bites

**The write that eats the previous one.** An application that retries uploads through a suspended window is not retrying an upload, it is overwriting the last copy. There is no `VersionId` in the response to record, and on the server I measured neither suspended `PUT` carried an `x-amz-version-id` header at all — so a client that keeps "the version I just wrote" for later comparison has nothing to keep. The absence is not an error; the write succeeded.

**The delete that looks reversible.** With versioning enabled, a simple `DELETE` inserts a marker and the data stays underneath it — the mechanism described in [the 204 that deletes nothing](/blog/delete-markers-204-does-nothing). Suspended, the same call behaves differently: it removes the `null` version, and the marker that replaces it contains no content. On the probe's second key, a 5 MiB object written while suspended, then deleted without a version ID, left zero versions and one marker with the ID `null`; `GET ?versionId=null` answered `404 NoSuchVersion`. The bytes were already gone.

**The lifecycle rule that destroys instead of expiring.** An `Expiration` action on a suspended bucket "creates a delete marker with `null` as the version ID. This delete marker replaces any object version with a null version ID in the version hierarchy, which effectively deletes the object." The rule reads like the same rule you used on a versioned bucket; in a suspended one it is a permanent delete.

| step | measured, SeaweedFS 4.50 | what AWS documents |
| --- | --- | --- |
| `PUT` while suspended | `200`, no version-id header, `null` row appears | version ID is `null` |
| second `PUT`, same key | `null` row replaced, version count unchanged | contents replaced, not versioned |
| `DELETE` while suspended | `0` versions, `1` marker, `404 NoSuchVersion` on the null ID | null version removed, marker inserted |
| `PUT` after re-enabling | new unique ID, null becomes noncurrent | new version, null retained |
| `DELETE ?versionId=null` | `204`, permanent, no marker | permanent delete of that version |

**The residue that survives the fix.** After re-enabling, the `null` version is a noncurrent version like any other: billed at the full storage rate, absent from `ListObjectsV2`, present in `ListObjectVersions` with the quoted string `"null"`. It is the same invisibility that lets [unfinished multipart uploads](/blog/incomplete-multipart-storage-leak) bill for months — the difference is that a null version sits in a list most tools already read, and gets filtered out because the ID does not look like one.

**The rule everyone thinks is broken.** `NoncurrentVersionExpiration` does apply to a null version that has become noncurrent; `head-object` simply never returns the `Expiration` header for a noncurrent version, which is why operators conclude the rule is ignoring it. The other half of the trap is the literal: tooling that maps a missing version ID to `null`, or that skips a `versionId` when the value is falsy, will happily target this slot. A re:Post thread about exactly this case shows the shape of the answer — a `head-object --version-id null` that returns `"VersionId": "null"` — and the CLI accepts `null` as an argument like any other ID.

## Doing it right

**1. Read the state before you change it.** Three answers, not two: `Enabled`, `Suspended`, or no `Status` element at all, which means never enabled.

```bash
aws s3api get-bucket-versioning --bucket acme-reports
```

**2. Decide whether the bucket can afford a suspended window.** Suspension is not a cost switch, it is a protection switch: from the first write onwards, overwrite and delete protection are gone for anything that touches the null slot. On a bucket where versioning exists to survive a bad `rm`, suspension is the failure mode, not the remedy.

**3. If the window is unavoidable, shorten it and copy what you cannot lose.** Snapshot or replicate the prefix before the first write, and note the date — every null version older than that date is data from the window.

```bash
aws s3api list-object-versions --bucket acme-reports --prefix reports/ \
  --query "Versions[?VersionId=='null'].[Key,Size,LastModified]" --output table
```

**4. After re-enabling, count the residue before deleting anything.** The listing above is the inventory; an S3 Inventory report gives the same answer at scale, with a version ID column. Multiply by your average object size to see whether it is 2 GB or 2 TB.

**5. Remove the null version deliberately, one call at a time, never from a default.** It is a permanent delete, and it is the one call in this article that cannot be undone:

```bash
aws s3api delete-object --bucket acme-reports --key reports/q4.pdf --version-id null
```

**6. Bound the residue that you cannot delete today.** A noncurrent rule with an explicit filter and a day count removes null versions on the same clock as any other old version:

```json
{
  "Rules": [{
    "ID": "expire-null-residue",
    "Status": "Enabled",
    "Filter": { "Prefix": "reports/" },
    "NoncurrentVersionExpiration": { "NoncurrentDays": 30, "NewerNoncurrentVersions": 3 }
  }]
}
```

**7. Deny the destructive path where it must not happen.** If a prefix must never lose its null version, the documented remedy is an explicit deny on `s3:DeleteObject` and `s3:DeleteObjectVersion` for the principals that must not run it — an ACL cannot carry a `Deny`, only a bucket policy can.

## How S3 Explorer fits

The null version is invisible wherever a tool lists objects rather than versions, which is why it survives audits: S3 Explorer's **Versions** tab shows each object's versions as rows with sizes and dates, the `null` one included, so the 7 MiB written during a suspended window is visible next to the 5 MiB the application reads — and removable from the same screen. Folder navigation with sizes answers the prefix-level question ("how much is this prefix really costing?") without a script, and **test connection** reports how many buckets the credentials actually reach before you point a profile at the wrong account. The practical setup for an AWS bucket — no endpoint to fill in, region-based routing and virtual-hosted addressing — is on [the AWS S3 connection page](https://s3explorer.accessdevops.com/providers/aws/?utm_source=blog&utm_medium=in_article&utm_campaign=re-enable-versioning-null-trap).

## Checklist

- [ ] `GetBucketVersioning` has been called on every bucket in the estate, and "no Status" is recorded separately from `Suspended`.
- [ ] The team knows that a suspended window removes overwrite and delete protection from the first write onwards.
- [ ] Any prefix written during a suspension has been snapshotted before the first write, or is accepted as loss.
- [ ] `ListObjectVersions` filtered on `VersionId == "null"` has been run, and the byte total written down.
- [ ] No script passes `--version-id null` unless a human typed the key name next to it.
- [ ] A `NoncurrentVersionExpiration` rule with an explicit filter covers the prefixes that accumulated null versions.
- [ ] The lifecycle rules that target suspended buckets have been re-read for `Expiration`, which deletes rather than expires there.
- [ ] The endpoint in use was probed once for the `x-amz-version-id` header on a suspended `PUT`, and the answer is on record.

## Sources

- [How S3 Versioning works](https://docs.aws.amazon.com/AmazonS3/latest/userguide/versioning-workflows.html), read 9 December 2026: every object has a version ID; with versioning not enabled "Amazon S3 sets the value of the version ID to `null`"; existing objects keep their `null` IDs when versioning is enabled; a `DELETE` with a version ID is permanent and inserts no marker.
- [Retaining multiple versions of objects](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html): three bucket states, and a versioned bucket that can never return to unversioned.
- [Adding objects to versioning-suspended buckets](https://docs.aws.amazon.com/AmazonS3/latest/userguide/AddingObjectstoVersionSuspendedBuckets.html): "automatically adds a `null` version ID to every subsequent object stored thereafter (using `PUT`, `POST`, or `CopyObject`)"; a second write replaces the null version's contents.
- [Deleting objects from versioning-suspended buckets](https://docs.aws.amazon.com/AmazonS3/latest/userguide/DeletingObjectsfromVersioningSuspendedBuckets.html): a `DELETE` "can only remove an object whose version ID is `null`"; "you'll lose the content for the null version when a delete marker replaces it"; the explicit-deny remedy on `s3:DeleteObject` and `s3:DeleteObjectVersion`.
- [Expiring objects](https://docs.aws.amazon.com/AmazonS3/latest/userguide/lifecycle-expire-general-considerations.html) and [Lifecycle configuration elements](https://docs.aws.amazon.com/AmazonS3/latest/userguide/intro-lifecycle-rules.html): in a suspended bucket an `Expiration` action "creates a delete marker with null as the version ID", which "replaces any object version with a null version ID … which effectively deletes the object"; `NoncurrentVersionExpiration` behaves as in a versioning-enabled bucket.
- [Troubleshooting versioning](https://docs.aws.amazon.com/AmazonS3/latest/userguide/troubleshooting-versioning.html): null delete markers accumulate as expired object delete markers; when versioning is suspended, AWS "marks the version ID as `NULL` on newly created objects".
- AWS re:Post, "S3 Lifecycle Rule failed to delete/expire noncurrent object with null version id": the noncurrent rule does apply to null versions, and the `Expiration` header is not returned for noncurrent versions or delete markers — the reason the rule appears not to fire.
- Measured 9 December 2026 with `scripts/null-version-probe.py` against SeaweedFS 4.50 (server header `SeaweedFS 30GB 4.50`), same sequence reproducible on moto, MinIO or a real bucket; diagram from `scripts/null-version-diagram.py`.
- Amazon S3 offer file, us-east-1, publication 2026-11-25: `TimedStorage-ByteHrs` $0.023 per GB-month. The 683.6 GiB and $15.72 figures are a worked example, not a measurement.
