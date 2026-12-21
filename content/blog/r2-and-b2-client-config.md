---
title: "R2 and B2: what changes in your client config"
description: "Four fields change between providers and three of them fail quietly: what Cloudflare R2 and Backblaze B2 expect, and what six endpoints answer to a wrong region."
date: 2026-12-21
author: "Clement Baranger"
tags: ["s3", "interop", "configuration"]
guide: provider-cloudflare
related: [path-style-versus-virtual-hosted, crc64nvme-new-integrity-default]
---

A profile that has worked against Amazon S3 for a year is copied into a second one: a new endpoint, a new key pair, and a region field somebody fills with `us-east-1` because that is what the old profile said. Cloudflare R2 accepts that value, since it documents `us-east-1` as an alias for its only region. Backblaze B2 asks for its cluster code instead, and the answers below show how little help an endpoint gives when the region string is the field that is wrong.

## The short version

- An S3 client configuration is four fields: an endpoint hostname, a region string that goes inside the request signature, an addressing mode, and a key pair. Three of the four are provider-specific.
- R2 has no regions. Cloudflare documents `auto` as the region for every bucket, accepts `us-east-1` and an empty value as aliases, and scopes the endpoint to the account ID.
- Backblaze B2 has one region per account and puts its cluster in the hostname — `s3.us-west-004.backblazeb2.com`. The region string is the same cluster code, and the endpoint URL has to match the account's region.
- Asked with a key that authenticates nothing, three endpoints answered `400 AuthorizationHeaderMalformed` and named the region they serve; three answered `403` and pointed at the key or the signature instead. A wrong region is not always reported as a wrong region.
- B2 refuses the account's master application key on the S3 API, lacks object tagging, IAM roles, website configuration and browser `POST` uploads, and caps an account at 100 buckets.

## What actually happens

A signature version 4 request carries the region twice. The hostname decides which endpoint answers — `s3.us-west-004.backblazeb2.com` is one cluster, `s3.us-west-002.backblazeb2.com` another — and the credential scope carries the region string the signature was computed for, as the `us-east-1` inside `Credential=…/20261221/us-east-1/s3/aws4_request`.

Those two are independent fields in a client form, and providers do not check them in the same order. Amazon validates the region string before it looks at the key: a request signed for `us-east-1` against `s3.eu-west-3.amazonaws.com` comes back `400 AuthorizationHeaderMalformed` with the expected region spelled out, even when the access key does not exist. Backblaze B2 checks the key first, so with a key that authenticates nothing there is no region answer to see.

To see what each endpoint says, `scripts/endpoint-probe.py` signs one `GET /` per target with the standard library only — no SDK, no credentials — using a 25-character key of the shape B2 issues. It sends the same request three times: with the region the endpoint serves, with `us-east-1`, and with `auto`.

```bash
python3 scripts/endpoint-probe.py --target aws-s3 --target backblaze-b2 --target wasabi
```

```text
target                 case           region       http code / message
aws-s3                 as configured  eu-west-3    403  InvalidAccessKeyId: The AWS Access Key Id you provided does not exist in our records.
aws-s3                 wrong region   us-east-1    400  AuthorizationHeaderMalformed: The authorization header is malformed; the region 'us-east-1' is wrong; expecting 'eu-west-3'
aws-s3                 R2 style       auto         400  AuthorizationHeaderMalformed: The authorization header is malformed; the region 'auto' is wrong; expecting 'eu-west-3'
backblaze-b2           as configured  us-west-004  403  InvalidAccessKeyId: The key '004deadbeefcafebabe000001' is not valid
backblaze-b2           wrong region   us-east-1    403  InvalidAccessKeyId: The key '004deadbeefcafebabe000001' is not valid
backblaze-b2           R2 style       auto         403  InvalidAccessKeyId: The key '004deadbeefcafebabe000001' is not valid
wasabi                 as configured  eu-central-1 403  InvalidAccessKeyId: The AWS Access Key Id you provided does not exist in our records.
wasabi                 wrong region   us-east-1    403  InvalidAccessKeyId: The AWS Access Key Id you provided does not exist in our records.
wasabi                 R2 style       auto         400  AuthorizationHeaderMalformed: The authorization header is malformed; the region 'auto' is wrong; expecting 'eu-central-1'
```

![Diagram: one signed request with the region written in the hostname and in the credential scope, and a six-row table of what each probed endpoint answered on 21 December 2026: AWS, Wasabi and OVHcloud return 400 AuthorizationHeaderMalformed naming the region; Backblaze B2 and DigitalOcean Spaces return 403 InvalidAccessKeyId naming the key; Google Cloud Storage returns 403 SignatureDoesNotMatch](/diagrams/r2-and-b2-client-config.svg)

Only AWS names the region for every value it refuses. Wasabi and OVHcloud do the same for `auto` alone, while `us-east-1` gets past their region check; B2 and DigitalOcean Spaces never mention it; Google Cloud Storage answers `Access denied.` whatever you send.

This does not prove a correct key would be accepted with a wrong region. It shows which endpoint names the region — the part you need when the credentials are the one thing you are sure about.

## Where it bites

**The credentials are fine and the error blames them.** `InvalidAccessKeyId` and `SignatureDoesNotMatch` are the two codes a client shows for "the secret is wrong". On B2 a key ID of the wrong length produces `InvalidAccessKeyId: Malformed Access Key Id` before the region is read; on OVHcloud and Google Cloud Storage a wrong credential scope comes back as a signature failure. Check the endpoint and the region string before rotating a key that worked an hour ago.

**A 5xx from B2 is JSON, not XML.** B2's introduction states that 4xx errors return the usual `<Error>` document while 5xx replies "include JSON diagnostics", so a parser that only reads XML sees an empty body on a server error.

**B2's region is the cluster, and the cluster is in the hostname.** Backblaze's [S3-Compatible API introduction](https://www.backblaze.com/apidocs/introduction-to-the-s3-compatible-api) says an account "is associated with a single region" and that endpoints take the form `https://s3.<region>.backblazeb2.com/<bucket>`. The same page lists the other differences: buckets are versioned by default, only the `private` and `public-read` canned ACLs exist, objects inherit their bucket's ACL, and SSE-KMS and signature version 2 are not supported.


**The master key is refused on S3.** Backblaze's prerequisites say plainly: "You cannot use your master application key with the S3-Compatible API." The access key is the application key ID and the secret is the application key itself — B2 labels them differently from every other provider, and the application key is displayed once.

**R2 has one endpoint per jurisdiction.** Cloudflare's [authentication page](https://developers.cloudflare.com/r2/api/tokens/) documents the account-scoped endpoint and three jurisdiction variants — `.eu.`, `.us.`, `.fedramp.` — noting that "most S3 clients will not let you configure multiple `endpoints`, so you'll generally have to initialize one client per jurisdiction". An EU-jurisdiction bucket does not answer on the plain hostname.

**Addressing style is not a taste.** R2 answers on a hostname scoped to the account rather than to the bucket, and Cloudflare's SDK samples turn virtual-hosted addressing off (`pathStyleAccessEnabled(true)` in the Java example). B2 supports both, with one exception on its [bucket naming page](https://www.backblaze.com/docs/cloud-storage-buckets): a name containing a period cannot use virtual-hosted addressing over HTTPS, because the wildcard certificate does not cover the extra label. The flag and its two failure modes are in [path-style versus virtual-hosted addressing](/blog/path-style-versus-virtual-hosted).

**What the provider does not implement does not announce itself.** B2's [S3-Compatible API page](https://www.backblaze.com/docs/cloud-storage-s3-compatible-api) lists ACLs, IAM roles, object tagging, website configuration and browser uploads to presigned `POST` URLs as unsupported; `Get Object Tagging` returns an empty tag set, and `x-amz-tagging` is rejected on `PutObject` and `CopyObject`. R2's [compatibility matrix](https://developers.cloudflare.com/r2/api/s3/api/) marks bucket policies, versioning configuration and every object-tagging call as unimplemented, and accepts CRC64NVME for whole objects only — the detail is in [which stores honour the new default checksum](/blog/crc64nvme-new-integrity-default).

| field | Cloudflare R2 | Backblaze B2 |
| --- | --- | --- |
| endpoint | `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` (jurisdiction subdomain if the bucket has one) | `https://s3.<region>.backblazeb2.com`, cluster code included |
| region string | `auto`; `us-east-1` and an empty value are documented aliases | the cluster code, e.g. `us-west-004` |
| addressing | path-style in Cloudflare's samples | both; path-style required for names containing a period |
| credentials | account or user API token with S3 auth | application key ID + application key; master key refused |

## Doing it right

**1. Read the endpoint from the provider, not from a blog post.** B2 prints the exact endpoint, cluster included, in the bucket's details; R2 uses the account ID from the dashboard URL, plus the jurisdiction subdomain if the bucket has one.

**2. Write the region string the endpoint expects.** R2 first, with boto3:

```python
import boto3

r2 = boto3.client(
    "s3",
    endpoint_url="https://a1b2c3d4e5f6example0000000000000.r2.cloudflarestorage.com",
    aws_access_key_id="…",
    aws_secret_access_key="…",
    region_name="auto",  # required by the SDK, not used by R2
)
print(len(r2.list_buckets()["Buckets"]), "buckets visible")
```

Then B2, where the region and the hostname carry the same cluster code:

```python
b2 = boto3.client(
    "s3",
    endpoint_url="https://s3.us-west-004.backblazeb2.com",
    aws_access_key_id="004example0b2keyid000001",
    aws_secret_access_key="K005EXAMPLEapplicationKeyDoNotUse00",
    region_name="us-west-004",
)
```

**3. Do the same in a profile if the tool takes profiles.** The AWS CLI accepts both fields, and the endpoint is the one people leave out:

```ini
[profile r2]
region = auto
endpoint_url = https://a1b2c3d4e5f6example0000000000000.r2.cloudflarestorage.com

[profile b2]
region = us-west-004
endpoint_url = https://s3.us-west-004.backblazeb2.com
```

**4. Probe the endpoint before touching the key.** One signed request with a dummy key answers "does this endpoint accept my region string" in a second, with no credentials needed:

```bash
python3 scripts/endpoint-probe.py --target backblaze-b2
```

A `400 AuthorizationHeaderMalformed` carries the expected region — copy it. A key or signature error means the region passed and the credentials are the next suspect.

**5. Confirm the addressing mode survives the bucket name.** If a B2 name contains a period, or the provider is R2, force path-style: `botocore.config.Config(s3={"addressing_style": "path"})` in boto3, a flag in most clients.

**6. Count the buckets after connecting.** Fewer buckets than expected is a token scoped to specific buckets (R2) or to one prefix (B2), not a broken signature.

## How S3 Explorer fits

The provider picker carries 25 presets in four groups, Cloudflare R2 and Backblaze B2 among them: choosing a tile fills the endpoint pattern, the region, the addressing style and the provider notes, so the four fields above arrive pre-set. **Test connection** validates the credentials and reports how many buckets they can actually see before the profile is saved — the same question as `list_buckets()` above — and each profile keeps its own endpoint and region. The settings, filled-in examples and usual failures for the first of the two are on [the Cloudflare R2 connection guide](https://s3explorer.accessdevops.com/providers/cloudflare/?utm_source=blog&utm_medium=in_article&utm_campaign=r2-and-b2-client-config).

## Checklist

- [ ] The endpoint was copied from the provider's console, cluster code or jurisdiction included.
- [ ] The region string matches what the endpoint serves (`auto` on R2, the cluster code on B2).
- [ ] The addressing mode is path-style for R2, and for any bucket name containing a period.
- [ ] The B2 key is an application key, not the account master key.
- [ ] A connection test reports the buckets the credentials can see.
- [ ] An error parser tolerates a JSON body on a 5xx from B2.

## Sources

- [Backblaze B2 — Introduction to the S3-Compatible API](https://www.backblaze.com/apidocs/introduction-to-the-s3-compatible-api), updated 11 December 2025: one region per account, `s3.<region>.backblazeb2.com`, master key not accepted on S3, v4 signatures only, versioned by default, no SSE-KMS, 5xx bodies are JSON.
- [Backblaze B2 — S3-Compatible API](https://www.backblaze.com/docs/cloud-storage-s3-compatible-api), updated 10 December 2025: unsupported features, `Get Object Tagging` returning empty tags, `x-amz-tagging` rejected on `PutObject` and `CopyObject`.
- [Backblaze B2 — Cloud Storage Buckets](https://www.backblaze.com/docs/cloud-storage-buckets): S3 API naming rules, addressing styles, a period in the name forbidding virtual-hosted addressing over HTTPS.
- [Cloudflare R2 — S3 API compatibility](https://developers.cloudflare.com/r2/api/s3/api/): `auto` as the bucket region, `us-east-1` and empty as aliases, unimplemented bucket policies and object tagging, CRC64NVME whole-object only.
- [Cloudflare R2 — Authentication](https://developers.cloudflare.com/r2/api/tokens/): account-scoped endpoint, jurisdiction endpoints, one client per jurisdiction.
- Measured 21 December 2026 with `scripts/endpoint-probe.py`: six endpoints, three region values, no valid credentials. The status, code and message quoted above are the responses as received.
