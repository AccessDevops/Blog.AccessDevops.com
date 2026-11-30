---
title: "Path-style vs virtual-hosted: one flag, two silent failures"
description: "The bucket name sits in the URL path or in the hostname. One form needs a DNS record and a wildcard certificate, the other needs neither."
date: 2026-11-30
author: "Clement Baranger"
tags: ["s3", "aws", "interop"]
guide: provider-aws
related: [presigned-url-leakage, resume-interrupted-multipart-upload]
---

A client that has worked against Amazon S3 all year answers `NoSuchBucket` against a MinIO server, for a bucket the console lists two screens higher. The keys are right, the bucket name is right, the policy is right. The request fails because it spells the bucket's name in the wrong part of the URL, and the server reads only one of the two places it could be.

## The short version

- An S3 request can name its bucket in the path — `s3.eu-west-3.amazonaws.com/invoices/app.log` — or in the hostname — `invoices.s3.eu-west-3.amazonaws.com/app.log`. Same bucket, same object, same signature algorithm.
- The hostname form turns the bucket into a DNS name. It needs a record that resolves and a certificate that covers it; the path form needs neither.
- A bucket name containing a dot cannot use the hostname form over TLS. The certificate is `*.s3.eu-west-3.amazonaws.com`, a wildcard matches exactly one label, and `my.bucket` is two. `curl` exits 60 before S3 answers.
- AWS supports both styles in all Regions today; the 2019 plan to retire path-style was postponed in September 2020 and never resumed.
- The cost of getting it wrong is an afternoon: the error names the bucket you asked for, never the way you addressed it.

## What actually happens

Every S3 client builds one of two URLs. In path-style the endpoint stays whole and the bucket becomes the first path segment: `https://s3.eu-west-3.amazonaws.com/invoices/app.log`. In virtual-hosted style the bucket moves into the hostname and the path starts at the key: `https://invoices.s3.eu-west-3.amazonaws.com/app.log`. The AWS User Guide states both formats and adds that "Currently, Amazon S3 supports both virtual-hosted-style and path-style URL access in all AWS Regions."

On the wire the difference is a single header. The request line still starts with `GET /app.log`; what changes is the `Host` header — `s3.eu-west-3.amazonaws.com` in one case, `invoices.s3.eu-west-3.amazonaws.com` in the other. A path-style server finds the bucket by splitting the path; a virtual-hosted server finds it by taking the leftmost label of the Host header. Everything downstream — DNS, TLS, caching, the signature — follows from that.

![Two columns showing where the bucket name sits in a path-style URL and in a virtual-hosted URL, and what each position requires in DNS, in the TLS certificate, and in what the server reads](/diagrams/path-style-versus-virtual-hosted.svg)

The style is part of the signature. SigV4 builds a canonical request that includes the `Host` header, so a URL signed path-style is rejected when replayed with the bucket in the hostname. That is why a presigned link cannot be "fixed" by rewriting its URL, and it is one more reason to treat [a leaked presigned URL as a live credential until it expires](/blog/presigned-url-leakage) rather than as a string you can edit.

Then there is the part most guides skip: the client, not the server, chooses the style, and SDK defaults differ. In botocore, `addressing_style` defaults to `auto`, documented as "Attempts to use `virtual`, but falls back to `path` if necessary." The AWS CLI does the same. So the same code behaves differently depending on the bucket name, the endpoint, and whether the endpoint is a DNS name at all.

The providers are not interchangeable here either. As of 30 November 2026:

| Provider | Path-style | Virtual-hosted | The constraint that matters |
| --- | --- | --- | --- |
| Amazon S3 | yes | yes, and default in SDKs | dotted names over TLS must use path-style |
| Cloudflare R2 | yes | yes, since 16 May 2022 | account-scoped endpoint, region `auto` |
| MinIO | yes, default | only with `MINIO_DOMAIN` | wildcard DNS and a wildcard SAN are also required |
| Backblaze B2 | yes | yes | a bucket with a period cannot use it over HTTPS |
| DigitalOcean Spaces | yes | yes | presigned URLs work with the CDN only in virtual-hosted form |
| Wasabi | yes | yes | the docs recommend path-style for bucket-name flexibility |
| Google Cloud Storage (XML API) | yes | yes | virtual-hosted cannot reach domain-named buckets |
| Ceph RADOS Gateway | yes | yes, with `rgw_dns_name` | certificates must be wildcard |
| OVHcloud Object Storage | yes | yes | single endpoint `s3.<region>.io.cloud.ovh.net` |

## Where it bites

**A dotted bucket over TLS.** This is the failure that produces no S3 error at all, because the connection never becomes HTTP:

```
$ curl -sI https://my.bucket.s3.eu-west-3.amazonaws.com/
curl: (60) SSL: no alternative certificate subject name matches target host name 'my.bucket.s3.eu-west-3.amazonaws.com'
```

The verbose handshake shows why: the server certificate is `CN=*.s3.eu-west-3.amazonaws.com`, and a wildcard covers one label. The same request with a dot-free name reaches S3 and gets a proper `<Code>NoSuchBucket</Code>`. AWS documents the workaround as "use HTTP or write your own certificate-verification logic", which for anything on the public internet is not a workaround. The correct answer is a bucket name without dots; AWS recommends "that you create buckets with DNS-compliant bucket names" for exactly this reason. Backblaze states the same restriction more bluntly: buckets with periods "must use path-style addressing".

**A self-hosted server that never enabled virtual-host.** MinIO and SeaweedFS both serve path-style out of the box and will not resolve a bucket from the Host header until told to. Measured on a local SeaweedFS started without the flag, asking for an existing object with the bucket in the hostname:

```
$ curl --resolve probe-addr.example.test:18333:127.0.0.1 \
    http://probe-addr.example.test:18333/hello.txt
<?xml version="1.0" encoding="UTF-8"?>
<Error><Code>NoSuchBucket</Code><Message>The specified bucket does not exist</Message>
<Resource>/hello.txt</Resource><BucketName>hello.txt</BucketName></Error>
```

Read `<BucketName>`: it is `hello.txt`, the key, because the server discarded the host label and fell back to path parsing, where the first segment became the bucket. The same container restarted with `-s3.domainName=example.test` answers `200` with the object's body. MinIO's equivalent is the `MINIO_DOMAIN` variable, and its docs are explicit that the variable alone is not enough: "Create a wildcard DNS record" for `*.<domain>`, and the certificate must carry "both the bare domain and the wildcard domain" in its SAN list.

**A local test that proves nothing.** Point a client at `http://127.0.0.1:18333` and ask botocore for each addressing style, logging the URL it actually sends:

```
path    -> http://127.0.0.1:18333/probe-addr?list-type=2&max-keys=1
virtual -> http://127.0.0.1:18333/probe-addr?list-type=2&max-keys=1
auto    -> http://127.0.0.1:18333/probe-addr?list-type=2&max-keys=1
```

All three are identical. An IP address cannot carry a bucket subdomain, so botocore silently falls back to path-style and the `virtual` flag is never exercised. A green integration test against `localhost` says nothing about virtual-hosted behaviour; only a hostname does.

**The wrong endpoint with path-style.** Path-style requests must go to the endpoint of the bucket's Region. AWS: access a bucket "with the legacy global endpoint or another endpoint that is different than the one for the Region where the bucket resides" and you "receive an HTTP response code 301 Permanent Redirect error". Clients that follow redirects blindly then re-send a signed request whose host changed, and the signature no longer matches.

## Doing it right

1. Decide the style from the provider's documentation, not from a working example on another host. The table above is the short form; the endpoint formats are `https://<bucket>.s3.<region>.amazonaws.com` for AWS virtual-hosted, `https://s3.<region>.amazonaws.com/<bucket>` for AWS path-style, `<account>.r2.cloudflarestorage.com` for R2, `<region>.digitaloceanspaces.com` for Spaces, `s3.<region>.backblazeb2.com` for B2.
2. Probe the endpoint before writing code. Two requests tell you what the server accepts:

```bash
# path-style: works against any endpoint, requires the bucket's region
curl -s -o /dev/null -w 'path  %{http_code}\n' \
  https://s3.eu-west-3.amazonaws.com/invoices/app.log

# virtual-hosted: DNS and certificate must both cover the bucket label
curl -s -o /dev/null -w 'vhost %{http_code}\n' \
  https://invoices.s3.eu-west-3.amazonaws.com/app.log
```

3. Set the flag explicitly in the client. `auto` is a heuristic, and a heuristic that changes with the bucket name is not a configuration:

```python
import boto3
from botocore.config import Config

s3 = boto3.client(
    "s3",
    endpoint_url="https://<ACCOUNT_ID>.r2.cloudflarestorage.com",
    region_name="auto",
    aws_access_key_id=ACCESS_KEY,
    aws_secret_access_key=SECRET_KEY,
    config=Config(s3={"addressing_style": "path"}),
)
```

4. Keep bucket names DNS-compliant and dot-free if you ever want the hostname form — and note that a dotted name forces path-style on AWS and B2 forever, which then rules out per-bucket CDN hostnames.
5. If you operate the storage server, enabling virtual-hosted style is three changes, not one: the server flag (`MINIO_DOMAIN`, `rgw_dns_name`, `-s3.domainName`), a wildcard DNS record, and a certificate with a wildcard SAN. Doing only the first produces the `NoSuchBucket` above; doing the first two produces a TLS warning in every browser.
6. Re-sign presigned URLs in the style the client will use, and re-sign after any change of endpoint. An upload signed for `s3.eu-west-3.amazonaws.com` will not resume against `invoices.s3.eu-west-3.amazonaws.com` — the same host-binding that makes [a resumed multipart upload re-sign each part](/blog/resume-interrupted-multipart-upload) also makes a stale presigned URL unusable after a style change.

## How S3 Explorer fits

S3 Explorer's connection form carries an explicit path-style toggle, and the 25 provider presets pre-fill it per provider, so a Cloudflare R2 profile starts path-style while an Amazon S3 profile starts virtual-hosted. "Test connection" then validates the credentials and reports how many buckets they can actually see before the profile is saved — a wrong addressing mode shows up immediately as zero buckets instead of as `NoSuchBucket` three folders deep in a sync job. The endpoint formats and the per-provider addressing defaults are on [the Amazon S3 provider page](https://s3explorer.accessdevops.com/providers/aws/?utm_source=blog&utm_medium=in_article&utm_campaign=path-style-versus-virtual-hosted).

## Checklist

- [ ] The client's addressing style is set explicitly, not left to `auto`.
- [ ] The endpoint used for path-style requests is the bucket's own regional endpoint.
- [ ] No bucket whose name contains a dot is addressed virtual-hosted over HTTPS.
- [ ] `curl` returns 200 in your chosen style, against a hostname — not against `127.0.0.1`.
- [ ] If you self-host, the server flag, the wildcard DNS record and the wildcard certificate are all in place.
- [ ] Presigned URLs are regenerated after any endpoint or style change.
- [ ] The test that runs in CI uses a real hostname, so the `virtual` flag is actually exercised.
