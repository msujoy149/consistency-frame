# Retention / privacy assessment — CF-WO-P1-006-R2-PREFLIGHT

Work order CF-WO-P1-006-R2-PREFLIGHT, branch
`feat/cf-p1-004-universal-production-brain`, PR #5 (open, Draft,
unmerged). Production: "Nadia and the River Light"
(p1006-r2-photorealistic-image-to-video). Provider: fal.ai, model
Kling Video v3 Pro image-to-video,
`fal-ai/kling-video/v3/pro/image-to-video`, endpoint
`POST https://queue.fal.run/fal-ai/kling-video/v3/pro/image-to-video`.

Sources: the revalidated official facts supplied with this work
order (verified from live fal.ai pages 2026-11-28) and the
provider record in `runtime/media_adapters.py`
(`provider-fal-video`). No paid call has been made; no credential
was read or used. Where a fact could not be confirmed from those
sources it is marked UNCONFIRMED, not filled in.

## Item-by-item assessment

- **What input image data is sent:** one keyframe per shot as a
  base64 data URI (`start_image_url`), 8 keyframes total — plus
  character element reference images as Base64 data URIs in the
  current runtime implementation (`frontal_image_url` plus
  `reference_image_urls`, prompt references `@Element1`/`@Element2`).
  **Transport-contract status: UNCONFIRMED for this exact endpoint.**
  The endpoint schema types these `*_url` fields as strings and
  its examples use HTTPS URLs. Generic fal CDN documentation says
  some models accept data URIs, but does not establish that this
  specific Kling v3 Pro endpoint accepts them in its `elements`
  fields. The implementation and local payload tests prove only
  what the client currently constructs, not what a live provider
  request accepts. Obtain explicit endpoint-specific provider
  confirmation before transmission; no live request was made. No real person's face is sent: the
  character is Nadia (DEMO-CHAR-002), a fictional project-local
  adult; no registered character reference and no private user
  character data is transmitted. The motion prompt text for each
  shot is also transmitted (it is the generation instruction).
  No voice sample is transmitted in this request (narration is
  generated separately and locally).
- **Which host receives the input:** `https://queue.fal.run`
  (fal.ai Model APIs queue), over HTTPS, authenticated with the
  allow-listed key supplied at run time. No other host receives
  the input images.
- **Whether input uploads are public or restricted:** inputs are
  sent as base64 data URIs inside the request body — they are
  NOT uploaded to the CDN first, so there is no public upload
  URL for an input image. This is distinct from SDK-style
  uploads, where a file is first uploaded to fal storage and
  given a URL: this production does not do that. Restriction of
  the transmitted payload itself depends on the request-history
  and logging behaviour below, not on a public/private upload
  flag.
- **Whether request history is disabled:** every request carries
  `X-Fal-Store-IO: 0`, which disables request-history payload
  storage. Scope limit: that header disables the stored
  request-history payload only — it does NOT equal zero data
  retention, and it does NOT disable application logging (see
  below). The current fal Media Expiration documentation states
  a 90-day default for request-history payloads when storage is
  enabled. This is not a guarantee for application logs or output
  media. The current request also carries `X-Fal-No-Retry: 1`
  because fal queue defaults to automatic retries; that header is
  intended to prevent provider-side retries that would bypass
  this runtime's attempt ledger. This retry header has no effect
  on retention.
- **How uploaded images are retained:** the transmitted keyframe
  (base64 data URI in the request body) falls under the request
  payload: retained 90 days by default, not stored when
  `X-Fal-Store-IO: 0` is sent. No separate uploaded-image
  retention applies because no input image is uploaded to
  storage first.
- **How generated clips are retained:** generated clips for THIS
  endpoint land on Google Cloud Storage — the model page's own
  output example is
  `https://storage.googleapis.com/falserverless/example_outputs/kling-v3/pro-i2v/out.mp4`
  — NOT on the fal CDN. The fal CDN lifecycle
  (`X-Fal-Object-Lifecycle-Preference`, expiration 7 days) does
  NOT apply to GCS outputs. No GCS retention period for these
  outputs was confirmed from the sources above: **UNCONFIRMED**.
  The older R2 record of "fal.media outputs kept at least 7
  days" describes fal CDN outputs, not this endpoint's GCS
  outputs, and must not be quoted as the retention for these
  clips.
- **Whether generated outputs are publicly accessible:** YES —
  plainly stated: GCS outputs are public-by-link. Anyone with
  the output URL can fetch the clip; there is no per-URL
  password, signed-URL expiry, or access list on it.
- **Whether the output host is covered by fal ACL:** NO. The fal
  CDN access control (`X-Fal-Object-Lifecycle-Preference`,
  `initial_acl`) applies ONLY to fal CDN v3 URLs
  (`https://v3b.fal.media/...`). It does NOT protect a GCS
  output URL. A GCS output cannot be restricted by any fal ACL
  setting.
- **Whether provider logs may retain content:** YES. Application
  logging is not disabled by the `X-Fal-Store-IO: 0` header or
  by the lifecycle/ACL headers. The provider's application logs
  may retain request content (including prompts and references
  to the transmitted images) under its own logging retention,
  which was not confirmed from the sources above.
- **Whether zero data retention (ZDR) is available and
  confirmed:** UNCONFIRMED. ZDR is NOT enabled by default for
  this endpoint, requires sales-team confirmation, is NOT a
  single setting, and does NOT disable application logging. No
  ZDR confirmation exists for this endpoint, and none is claimed
  here.

## Verdict: generation operation BLOCKED on privacy grounds

**BLOCKED.** The outputs of this endpoint are public-by-link on
GCS (`storage.googleapis.com/falserverless/...`) and cannot be
restricted by the fal CDN ACL, which covers fal CDN v3 URLs
only. That limitation cannot be fixed by a header, a setting, or
a different request shape in this round. The owner must
explicitly accept public-by-link outputs — i.e. accept that
anyone with a clip URL can fetch it — or the generation
operation stays BLOCKED. This is recorded here rather than
hidden: Gate B carries the same limitation, and no paid
generation may run until the owner accepts it in writing there.

The input side is less exposed (fictional character only, no
real face, base64 data-URI transmission, request-history payload
storage disabled by header), but the input-side measures do not
change the output-side verdict: the clips themselves would be
public by link.


## R1/R2 implementation reconciliation — 2026-12-22

This section supersedes any ambiguity in the earlier Item-by-item
assessment above. It records current implementation facts separately
from provider-confirmed facts.

- **Client behavior:** `runtime/image_to_video.py` currently converts
  the start keyframe and the character element reference files to
  Base64 data URIs. No pre-upload to fal CDN is performed by this
  path. Local unit tests verify the generated payload shape only.
- **Endpoint support:** the selected endpoint schema calls the fields
  `frontal_image_url` and `reference_image_urls`, both strings; its
  examples show HTTPS URL values. fal's general file-input guidance
  says URLs are universally accepted and that only some models accept
  data URIs. The exact Kling endpoint's support for data URIs in
  element fields has not been confirmed. **UNCONFIRMED — BLOCKED**
  pending endpoint-specific provider confirmation. No live request
  was made to test it.
- **Request payload retention:** current fal Media Expiration
  documentation says request history is stored for 90 days by default
  and can be disabled with `X-Fal-Store-IO: 0`. This switch does not
  establish ZDR and does not disable all application logging.
- **Queue retries:** the current request contract adds
  `X-Fal-No-Retry: 1`, to prevent the queue's default provider-side
  retry policy from exceeding the application's persistent attempt
  accounting. This behavior has not been exercised against a live job.
- **Generated output:** the selected endpoint example returns a
  `storage.googleapis.com/falserverless/...` URL. Public-by-link
  exposure remains a documented risk; the object's ACL, retention
  and expiry are not confirmed by the fal CDN lifecycle policy.
  **UNCONFIRMED — BLOCKED.**
- **ZDR:** still UNCONFIRMED; do not describe the endpoint as ZDR.

Sources checked 2026-12-22:

1. fal Media Expiration / retention:
   https://fal.ai/docs/documentation/model-apis/media-expiration
2. fal queue request headers and retry policy:
   https://fal.ai/docs/model-apis/model-endpoints/queue
3. Exact endpoint schema and request/response example:
   https://fal.ai/models/fal-ai/kling-video/v3/pro/image-to-video/api
4. General fal CDN file-input guidance (not a substitute for exact
   model support): https://fal.ai/docs/model-apis/model-endpoints/cdn

No paid request, real image upload, real keyframe, character reference,
I2V clip or final MP4 was produced in this review. Gate B remains
BLOCKED until the transmission contract and public-by-link output
exposure are explicitly resolved and accepted by the owner.


## R2 executor-safety reconciliation — 2026-12-22

The following code-level controls are now implemented in the local R2 corrective working tree and are being regression-tested before the PR is updated:

- Each plan hash covers effective per-shot request fields, including prompt, keyframe digest, character element-reference digests, output profile, duration, audio mode, rate tier and request options. Raw image bytes are not written to diagnostics.
- Executor authorization is independently revalidated from the original authorization record before execution and before each shot; a `READY` flag or copied budget fields are not authority.
- The ledger reserves the cost and billable attempt atomically before provider I/O; reservations survive process restarts and fail closed as uncertain after a crash.
- Provider automatic retries are explicitly disabled in the request contract with `X-Fal-No-Retry: 1`; live provider behavior remains unexercised.
- Plan totals retain mill precision (USD 0.001), rather than rounding the sum of multiple shots down to cents before authorization.

This section describes implementation controls, not a change to the privacy verdict. The exact endpoint's acceptance of data URIs in character element fields remains **UNCONFIRMED**. The endpoint's generated GCS outputs remain public-by-link with unconfirmed GCS ACL, retention and expiry; ZDR remains unconfirmed. Gate B remains BLOCKED. No paid request or real media generation has been performed.
