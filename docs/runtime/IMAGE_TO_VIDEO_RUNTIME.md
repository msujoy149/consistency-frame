# Image-to-video runtime (CF-WO-P1-006-R2)

The image-to-video runtime (`runtime/image_to_video.py`) is the
tenth P1 runtime component. It turns a verified photorealistic
keyframe into a genuine video clip through a real provider
image-to-video execution — and it refuses to do anything else.
It sits on the P1-005 execution runtime
(`docs/runtime/PROVIDER_ADAPTERS.md`): the provider contract
builds the request, the HTTP adapter submits / polls /
retrieves, and this runtime adds the authorization gate, the
idempotency ledger, clip verification, and motion validation.
The R2 driver
(`scripts/run-p1006-r2-photorealistic-render.py`) runs the
validation and planning stages and fails closed while no
authorized execution exists.

## What it is for

One verified keyframe, one provider generation, one verified
clip — per shot, with the counts derived from the script. The
runtime answers five questions:

1. Is the source image the verified keyframe, byte for byte?
2. Is there an explicit authorization record covering this
   provider, model, operation, generation count, and every
   transmitted asset?
3. Did the provider accept exactly one submission for this
   shot (never a duplicate, never an auto-resend of an
   uncertain one)?
4. Is the returned clip the right container, codec, duration,
   and geometry — and does it actually move?
5. Is there any on-screen text in the plan or the clip?

It never answers a sixth question — "is this good enough to
ship?" — that is the named human reviewer's decision, and the
delivery manifest stays BLOCKED until one is supplied.

## The selected provider

fal.ai Kling Video v3 Pro (Image to Video), endpoint
`fal-ai/kling-video/v3/pro/image-to-video`, provider id
`provider-fal-video`. The contract
(`runtime/provider_contracts.py::FalVideoContract`) is the
authority for the request shape: `start_image_url` is the only
required field (public URL or base64 data URI, ≤ 50 MB,
≥ 300×300 px, aspect 0.40–2.50); `prompt` ≤ 2500 chars;
`duration` is a string enum "3"–"15"; `generate_audio`
defaults true (native audio); `end_image_url` optional;
`elements` is a list of KlingV3ComboElementInput — one
element per character, in prompt-reference order
(`frontal_image_url` required, `reference_image_urls` 1–3
additional angles, at least one image per element; each image
field accepts a public URL or a base64 data URI — this
production sends base64 data URIs; the prompt references them
as `@Element1`, `@Element2`, ...;
`video_url` only on one element per request — refused here,
this production uses image elements only; `voice_id`
unused — generation runs with `generate_audio` false);
`negative_prompt` ≤ 2500; `cfg_scale` 0–1;
`enable_safety_checker` defaults true. There is NO
aspect-ratio or resolution field: the output follows the
start image's aspect (a 9:16 keyframe yields a 9:16 clip) at
up to 1080p.

`multi_prompt` is intentionally unused by design: the
provider documents it, but this production builds one shot
per generation with a single prompt (see
`docs/implementation/CF-WO-P1-006-R2-PREFLIGHT-corrections.md`
§4).

The queue lifecycle: submit POST to
`https://queue.fal.run/<endpoint>`; the submit response carries
`request_id`, `status_url`, `response_url`, `cancel_url`; the
status endpoint returns IN_QUEUE / IN_PROGRESS / COMPLETED; a
completed job's result is a second GET on `response_url`
(`video: {url, content_type, file_size, file_name}`); cancel is
PUT on `cancel_url`. Output URLs for this endpoint land on
Google Cloud Storage under `storage.googleapis.com/falserverless/`
(per the model page's own output example,
`https://storage.googleapis.com/falserverless/example_outputs/kling-v3/pro-i2v/out.mp4`) —
the fal CDN v3 origin (`v3b.fal.media`) is also permitted
where actually used, and fal CDN files are kept at least 7
days. Server errors (HTTP 500+) are never charged; a
422 may be charged if GPU time was spent. A failed job reports
COMPLETED at the status endpoint with the error in the result
payload — a literal `FAILED` status value is not part of the
documented API and the contract refuses it as malformed.

Pricing (fal.ai list prices, checked 2026-11-28:
https://fal.ai/learn/tools/kling-3-0-pro-vs-sora-2-pro
and
https://fal.ai/learn/tools/seedance-2-0-vs-kling-3-0;
the official API schema page lists no pricing): Kling 3.0 Pro
1080p — without elements $0.112/s audio off, $0.168/s audio
on, $0.196/s voice control; with elements $0.224/s audio off,
$0.336/s audio on, $0.392/s voice control. The $0.112/s rate
applies ONLY WITHOUT elements. The runtime prices per-shot by
elements usage: a shot carrying an `elements` array is priced
at the with-elements rate, a shot without elements at the
without-elements rate. The preflight plan (8 clips × 6 s,
audio off, with elements) estimates $10.75 (48 s × $0.224/s,
$1.344 per 6 s shot). The R2 plan (8 clips × 6 s, with audio,
without elements) estimated $8.06.

## Source image validation

`validate_source_image(path, expected_sha256=None,
output_profile=None)`:

- The file must exist and be ≤ 50 MB (the provider limit).
- When an expected SHA-256 is given, the file's hash must match
  it exactly.
- ffprobe must report a codec of png, mjpeg, or webp; the image
  must be ≥ 300×300 px.
- The image must conform to the selected output profile
  (`validate_output_profile()`; R1): the production profile is
  portrait 9:16, 1080x1920, with 0.005 absolute aspect
  tolerance. A landscape image cannot pass a portrait-only plan
  by accident. `build_execution_plan()` validates every keyframe
  against the profile and BLOCKS non-conforming ones before any
  provider submission. There is no silent stretch, distortion,
  or conversion.

`keyframe_data_uri(validated)` builds the base64 data URI from
a validated image only — an unvalidated image never becomes a
transmitted URL.

## The authorization gate

`validate_authorization(authorization, provider_id, model,
operation, required_generations, scope_asset_ids)` returns the
list of errors (empty = authorized). The record must:

- name who authorized it (`authorized_by`, non-empty string);
- name the exact provider, model, and operation;
- carry a generation budget (`max_generations`, an integer, not
  a boolean) covering the required generations;
- carry a `scope` list containing every asset id that will be
  transmitted (reference ids and keyframe asset ids);
- not be expired (`expires_at`, when present, must be in the
  future);
- carry mandatory monetary limits (R1): `max_total_spend_usd`
  (maximum total authorized spend, covering the initial cost
  only), `max_retry_spend_usd` (maximum retry spend, covering
  the retry reserve separately), `max_generated_seconds`, and
  `max_billable_attempts` (including retries). Missing,
  malformed, or negative limits are rejected before any
  submission. Money is compared with `decimal.Decimal` — no
  float rounding. The runtime calculates the total planned
  initial cost and the retry reserve and refuses submissions
  that would exceed either budget; the worst case is their sum.
- carry `plan_hash` — the SHA-256 of the canonical material plan
  content. An authorization cannot be silently reused for a
  materially changed plan: a changed hash fails authorization.

A missing record is refused — there is no implicit
authorization. `require_authorization` raises
`ImageToVideoError` (code `authorization-denied`) on any error.
`execute_i2v_plan` refuses a BLOCKED plan with the same code
before any submission, and the R2 driver never holds an
authorization record at all.

## Idempotency and uncertain submissions

`idempotency_key(project_id, shot_id, provider_id, model,
keyframe_sha256, prompt, ...)` is the SHA-256 of canonical
material covering the complete effective shot request: duration,
audio mode, character element-reference content hashes, output
profile, pricing tier and provider request options in addition
to the original identity fields. Raw image bytes and secret
values are never embedded in hash diagnostics. Decimal pricing
values are canonicalized before hashing.

`SubmissionLedger` uses an atomic JSON store and a cross-process
lock for production execution. Before provider I/O, it reloads
the current ledger under lock, checks the complete plan-wide
budget and attempt ceilings, then persists a `reserved` attempt
with the exact cost. Only after the provider result is known is
the reservation finalized as submitted/running/done/failed.
A process crash leaves `reserved`, which is treated as uncertain
and cannot be auto-resubmitted. Each attempt includes its cost
and timestamp. The one-retry-per-shot ceiling (two billable
attempts total) and plan-wide attempt, initial-spend and
retry-spend ceilings are enforced across ledger instances and
restarts. The application sends `X-Fal-No-Retry: 1` to avoid
provider queue retries bypassing this accounting.

The public `submit_i2v_generation` entrypoint is intentionally
disabled for independent paid submissions. Production I2V must
run through `execute_i2v_plan` with an independently supplied
authorization record. The private adapter submission helper is
not an authorization boundary and must not be called by an
external integration.

## Request building and submission

`build_i2v_request(provider_id, model, prompt,
start_image_url, duration_seconds=6, generate_audio=True, ...)`
delegates to the provider contract. Preparation only: no
submission, no charge.

`submit_i2v_generation(...)` is the public compatibility guard
and refuses direct use with `authorization-denied`; production
submission is available only through `execute_i2v_plan`.
The internal `_submit_i2v_generation` helper is not a public
security boundary and is reserved for the executor and mock-only
unit tests.
`poll_i2v_generation(adapter, job_id, context, max_polls=60,
poll_interval_s=5)` polls to completion or failure; running
out of polls raises `poll-timeout` and never claims completion.

The adapter builds its own request from packet + context
through the same contract, so the execution context must carry
the I2V inputs (`start_image_url`, `duration`,
`generate_audio`) — otherwise the adapter cannot rebuild the
contract-built request, and execution refuses a translation
that does not match. The adapter-served task type is
`video-generation`; the operation `generate-video-from-image`
is the authorized operation recorded on the plan and the
authorization record, not the adapter task type. The poll
context must carry the queue URLs from the submit response
(`status_url`, `response_url`, `cancel_url`) — fal.ai has no
poll template, and the adapter's async submit return carries
them for exactly that reason.

## Elements conditioning

One element per recurring character, built from the approved
identity binding (`schemas/character-identity.json`):
`frontal_image_url` (the main frontal view) plus 1–3
additional angle references (`reference_image_urls`). The
contract (`validate_fal_video_elements`) requires every
element to carry its frontal image and 1–3 references, and
the prompt to reference exactly `@Element1`..`@ElementN`;
`video_url` and `voice_id` are refused.

Roles are separate by design:

- The keyframe (`start_image_url`) is the COMPOSITION and
  scene context for one shot. It is shot-specific and stays
  separate from `elements`.
- An elements entry is IDENTITY PRESERVATION for one
  recurring character: the SAME approved references on every
  shot containing that character.
- A shot without that character gets NO elements entry —
  never an unrelated reference.

`validate_reference_asset` checks each reference before
transmission (file exists, size within the provider limit,
SHA-256 matches the asset manifest, decodes as a supported
image with known dimensions, identity approved at project
level, transmission permission recorded). A missing or
pending reference BLOCKS the plan — never a silent
substitution, never a skipped element. `build_execution_plan`
takes optional `identity_bindings` (shot id → bindings);
when supplied, every character shot must carry a valid
approved binding, its reference asset ids join the
authorization scope, and a prompt/elements mismatch blocks
the plan at plan time. When no bindings are supplied the
legacy path is unchanged.

Transmission: the element reference images are sent as
base64 data URIs in the request body, built from the
validated local files by `build_elements_payload` (the same
mechanism as the keyframe data URI) — they are NOT uploaded
to a CDN first, and no public URL for a reference is ever
needed. Both representations are supported by the provider:
the official fal.ai API page for this endpoint
(https://fal.ai/models/fal-ai/kling-video/v3/pro/image-to-video/api,
read 2026-11-28), Files section, states "Some attributes in
the API accept file URLs as input. Whenever that's the case
you can pass your own URL or a Base64 data URI." and "You
can pass a Base64 data URI as a file input. The API will
handle the file decoding for you." The element image fields
(`frontal_image_url`, `reference_image_urls`) are file-URL
attributes of this endpoint, so data URIs are a supported
representation; the contract (`validate_fal_video_elements`)
accepts a public URL or a base64 data URI and refuses
anything else. The earlier report wording "as URLs" for
element references was wrong and is corrected here (the
authorization sheet is corrected separately). Privacy /
retention: because the references travel as data URIs in the
request body, no reference file is hosted anywhere before
the call; `X-Fal-Store-IO: 0` disables request-history
payload storage (it does NOT equal ZDR — see Retention
headers). Error hygiene: no error message on the
elements/keyframe path ever contains a data URI or base64
blob — failures name the asset id, the local path, or a
SHA-256 prefix only (pinned by
`tests/test_p1006_r2_preflight_r1_elements.py`).

No identity preservation is claimed to be perfect: elements
conditioning is a provider input, and whether the generated
frames kept the identity is decided afterwards by human
review of real frames
(`record_character_drift_review`: per-frame pass/fail/
not-checked checks; the overall verdict is derived, and
there is no verdict at all until frames have actually been
checked). No generated frames exist yet, so no review is
completed.

## GCS output policy

For this provider/model contract only, the URL policy
permits exactly these output origins:

- `https://storage.googleapis.com/falserverless/...` —
  path prefix `/falserverless/` only;
- `https://v3b.fal.media/...` — the fal CDN v3 origin,
  where actually used;
- `https://fal.media/...` — the legacy fal CDN host, kept
  for the existing mock-tested path.

Any other GCS path or bucket, any other host, localhost,
private IP, link-local, reserved, metadata, and disallowed
destinations are rejected, and every redirect hop is
validated against the same policy before it is followed.
The fal CDN ACL does NOT protect a
`storage.googleapis.com` output URL: for this endpoint the
model page's own output example is GCS, so GCS outputs are
public-by-link — that discrepancy (retention page says fal
CDN, model page shows GCS) is recorded in
`docs/implementation/CF-WO-P1-006-R2-PREFLIGHT-corrections.md`
§2. No authorization header is sent to a result-download
URL. Downloads are validated as `video/mp4` (content type
plus MP4 `ftyp` magic bytes); an HTML error page in place
of media is refused with no partial file left behind. The
original provider result URL is recorded in redacted form
only (`scheme://host/path`, no query string).

## Retention headers

Every fal-video request carries `X-Fal-Store-IO: 0`
(disables request-history payload storage) and
`X-Fal-Object-Lifecycle-Preference` (JSON:
`{"expiration_duration_seconds": 604800, "initial_acl":
{"default": "forbid"}}` by default). Scope limits,
recorded in the code and in the truth table
(`fal_retention_truth_table`): the lifecycle/ACL header
applies to fal CDN v3 outputs ONLY — it does NOT protect
GCS outputs; `X-Fal-Store-IO: 0` does NOT equal ZDR; ZDR
is UNCONFIRMED for this endpoint and is never claimed.
The full truth table is in
`docs/implementation/CF-WO-P1-006-R2-PREFLIGHT-corrections.md`
§3.

## Clip verification

`verify_generated_clip(path, expected_duration_seconds,
expected_width=None, expected_height=None,
duration_tolerance_s=1.0)`:

- The file must exist and probe as an MP4 container.
- It must have a video stream, and the codec must be H.264.
- The measured duration must be within tolerance of the
  requested duration.
- When an expected geometry is given, width and height must
  match exactly.

The returned record carries the SHA-256, byte size, format,
codecs, native width/height, duration, and frame rate. The
native resolution is always recorded separately from any later
upscale: a clip that needed resizing is reported with its
native geometry here.

## Motion validation

`validate_clip_motion(video_path, num_frames=8, work_dir)`
samples evenly spaced frames via ffmpeg to 64×36 grayscale
PGM (parsed with the stdlib — no image library) and classifies
them with `classify_motion`.

Each consecutive pair is classified from measured mean absolute
pixel diffs (centre region = middle 50%, border = the rest)
plus a best-rigid-translation search (±4 px):

- **static** — whole-frame diff below the still threshold
  (1.0): the frames are effectively unchanged.
- **camera-only** — the pair differs only by a rigid
  translation whose residual is below the still threshold (a
  pan over a still), or movement lives at the edges while the
  centre subject region is unchanged (a zoom over a still).
- **subject-motion** — the centre subject region changes while
  the background stays still.
- **mixed** — both subject region and background change.

The overall classification is the strongest pair verdict
present (subject-motion beats mixed beats camera-only beats
static). `passes` is True only for subject-motion and mixed.
Thresholds are detection thresholds on measured diffs, NOT
quality scores — no numeric motion score is ever invented or
reported as a grade.

Verified behaviour: identical frames → static (rejected); a
rigidly shifted pair → camera-only (rejected); a centre-only
change → subject-motion (passes); a whole-frame change →
mixed (passes); a slow zoompan over a smooth photographic
still → static (rejected — the per-frame change is
sub-pixel). **Known limitation:** a zoom over a
high-frequency test pattern changes enough pixels to measure
as mixed; pixel-diff classification alone cannot reliably
distinguish every zoom from subject motion. The architectural
guards carry that case: the local asset stage refuses
`i2v-clip` outright, execution accepts only provider clips,
and human visual review is the final gate. The classifier is a
backstop, not the sole guard.

## Text-overlay prohibition

`TEXT_OVERLAY_POLICY` is all six flags False:
`text_overlay_enabled`, `subtitle_burn_in_enabled`,
`keyword_overlay_enabled`, `subtext_overlay_enabled`,
`title_card_enabled`, `watermark_enabled`.
`validate_text_overlay_policy` requires every flag present,
boolean, and False; a missing, True, non-boolean, or unknown
flag is an error naming the flag.

Every composed motion prompt ends with the prohibition clause:
"No visible text, writing, signage, typography, subtitles,
captions, watermarks, or logos."

Text detection is human review only:
`record_human_text_review(clip_path, reviewer, text_found,
notes)` records one reviewer's verdict (method recorded as
"human-visual-review (no OCR)"), and
`validate_human_text_reviews(reviews, clip_paths)` requires a
review for every clip and fails any clip where text was found.
This module performs no OCR and never claims an automated text
check.

## Motion prompts

`validate_motion_prompt(motion)` requires a dict with seven
non-empty fields, in order: `subject`, `face`, `body`,
`hand_prop`, `hair_cloth`, `environment`, `camera`. Camera
movement alone is never motion — every other field must also
be specified. `build_i2v_motion_prompt(motion)` joins the
fields with "; ", appends the text-prohibition clause, and
refuses a result over 2500 characters (the provider limit).

## Script-derived counts

`derive_project_counts(project, shots, voice_lines)` computes
every count from the inputs — scenes (distinct `scene_id`
values), shots, keyframes (= shots), clips (= shots), lines,
per-shot clip duration, and total video runtime (the sum of
the per-shot clip durations). No count is fixed in advance;
the current counts (6 scenes, 10 shots, 10 keyframes, 10 clips,
8 lines, 60 s) are what the script analysis produces, not what
any constant declares. `clip_duration_seconds` is the shared
duration only when all shots agree, otherwise `None` (R1).

## Execution plan

`build_execution_plan(project, shots, authorization=None,
duration_seconds=None, generate_audio=True)` is pure: it never
submits and never charges. Each shot's own
`visual.duration_seconds` drives its generation entry, its
cost, the total generated seconds, the retry reserve, and the
worst-case spend (R1); durations must be whole seconds in 3–15
or the plan is BLOCKED. The global `duration_seconds` parameter
is retained but IGNORED (default now `None`) — it is never
substituted for a shot's duration. The plan is READY only when
the script is approved, every shot has a verified keyframe, every
motion prompt is valid, the text policy is valid, and the
authorization record covers the provider, model, operation,
generation count, and every transmitted asset. Otherwise the
plan is BLOCKED with the exact reasons, plus the per-shot
generation entries (idempotency key, composed prompt,
duration, audio flag), the derived counts, the provider rate,
and the estimated cost. Costs and plan/retry totals retain
USD 0.001 precision; no cent-level rounding-down is permitted
before budget authorization. With `identity_bindings`
supplied, a character shot also needs a valid approved
binding (its generation entry carries the built `elements`
array); a missing, pending, or prompt-mismatched binding
blocks the plan. The plan records `zdr_status:
UNCONFIRMED` — ZDR is never claimed.

## Execution

`execute_i2v_plan(plan, *, authorization, adapter, delivery_root,
ledger, output_dir, work_dir, registry=None, ...)` requires the
original independent authorization record. Before execution and
again before every shot submission it recomputes the canonical
plan identity, checks the authorization fingerprint, recalculates
pricing from the provider/model tier, verifies output geometry,
asset/keyframe identities, scope, durations, spend limits and
attempt limits. A mutated prompt, reference, profile, duration,
pricing option or copied authorization field is rejected before
adapter submission. A READY label alone grants no authority.
Per generation: validate the keyframe → data URI → build the
request → atomically reserve spend/attempt via the persistent
ledger → submit → finalize reservation → poll → verify the clip
→ motion-validate → register via
`production_assets.register_asset` (with provider/model/job
id/keyframe SHA/native geometry/motion classification in the
generation record). A failed or motion-rejected clip raises
and stops the run — no partial final video is ever assembled
from a failed clip.

## What this runtime does not do

- It never generates a still animation as a substitute for
  I2V. The local asset stage refuses `i2v-clip`
  (`runtime/production_assets.py::visual_argv`); FFmpeg stays
  for codec/resolution/framerate conversion, audio mixing,
  cutting, concatenation, transitions, and final encoding.
- It never calls a paid provider without an explicit
  authorization record.
- It never claims a real execution that did not happen. Tests
  use mock transports and a mock adapter, labelled mock.
- It never performs OCR or claims an automated text check.
- It never claims ZDR, and never claims identity preservation
  is perfect — the drift review of real generated frames
  decides that, and no such review is completed.
- It never registers a character: Nadia (DEMO-CHAR-002) is
  project-local, and the R2 driver checks the isolation.
